"""A learner taking a course built with AI: lessons with Lumi, scenarios and role-plays, filed by
lesson and enrollment, and whether the course counts as passed.

A lesson's AI part is one block: `lumi` teaches its key ideas, `scenario` asks one choice, and
`roleplay` is a conversation the grader scores. The check is an ordinary LMS Quiz. A lesson counts
as complete once its block has a result, through the same progress rows as any other lesson; the
course counts as passed once every lesson is complete and the course's own rules are met."""

import json
from functools import cache
from typing import TYPE_CHECKING, Any

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, getdate, now_datetime, time_diff_in_seconds

from lms.lms import telemetry
from lms.lms.access.lesson import get_locked_lessons
from lms.lms.ai import (
	about_learner,
	characters,
	conversation,
	course_plan,
	ideas,
	learner,
	material,
	openings,
	setup,
	situations,
)
from lms.lms.doctype.lms_enrollment.lms_enrollment import update_enrollment
from lms.lms.doctype.lms_quiz_submission.lms_quiz_submission import delete_attempts
from lms.lms.lessons.completion import save_progress
from lms.lms.lessons.progress import get_course_progress
from lms.lms.utils import acting_as

if TYPE_CHECKING:
	from lms.lms.ai.learner import Outline
	from lms.lms.doctype.lms_enrollment.lms_enrollment import LMSEnrollment
	from lms.lms.doctype.lms_lesson_evidence.lms_lesson_evidence import LMSLessonEvidence


EVIDENCE = learner.LESSON_EVIDENCE
SCORED_KINDS = ("scenario", "roleplay")
DEFAULT_PASS_MARK = 70
# The LMS Course fields that decide whether a learner passed.
PASSING_RULES = ["require_passing_score", "passing_score", "require_acknowledgement", "require_sign_off"]
# The grader's session is named for the one role-play result it may grade.
GRADER_TITLE = "Grade {0}"
# A grader that has not answered by then has failed, so finishing again sends a new one.
GRADING_FOR = 10 * 60


# Enrollment


def get_enrollment(course: str, member: str | None = None) -> "LMSEnrollment":
	"""The learner's own enrollment in the course."""
	name = frappe.db.get_value(
		"LMS Enrollment", {"course": course, "member": member or frappe.session.user}, "name"
	)
	if not name:
		frappe.throw(_("Enroll in this course first."), frappe.PermissionError)
	return frappe.get_doc("LMS Enrollment", name)


def _lesson(lesson: str) -> tuple[str, str, dict]:
	"""The course, the AI block kind and its data for a lesson, or an error when it has none."""
	course = frappe.db.get_value("Course Lesson", lesson, "course")
	if not course:
		frappe.throw(_("This lesson no longer exists."), frappe.DoesNotExistError)
	kind = learner.lesson_kind(lesson)
	if not kind:
		frappe.throw(_("This lesson has no AI part."), title=_("Not an AI Lesson"))

	# The same lock as any lesson: one opens once the lessons before it are done.
	if lesson in get_locked_lessons(course):
		frappe.throw(_("Finish the lessons before this one first."), frappe.PermissionError)
	return course, kind, learner.ai_block(lesson, kind)


def _require_kind(kind: str, wanted: str) -> None:
	if kind != wanted:
		frappe.throw(_("This lesson is not a {0}.").format(_(wanted)), title=_("Wrong Lesson"))


# What the learner sees


def lesson_state(lesson: str) -> dict:
	"""The lesson's AI part as the learner sees it, their result so far, and the course's state."""
	course, kind, data = _lesson(lesson)
	enrollment = get_enrollment(course)
	evidence = _evidence(enrollment.name, lesson)
	state = {
		"lesson": lesson,
		"title": frappe.db.get_value("Course Lesson", lesson, "title"),
		"kind": kind,
		"content": learner_view(kind, data),
		"evidence": evidence and _evidence_view(evidence),
		"done": _is_done(evidence),
		"course": refresh_enrollment(enrollment.name),
	}
	if kind == "lumi":
		state["resume_session"] = _conversation_to_resume(evidence, enrollment.member)
		doc = frappe.get_doc(EVIDENCE, evidence.name) if evidence else frappe._dict(idea_state=None)
		state["ideas"] = _checklist(doc, learner.lesson_key_ideas(lesson, course))
		# A finished lesson shows every idea understood, unless a run through it again is open:
		# one left unfinished a day ago must not show a finished lesson as half known.
		if _is_done(evidence) and not state["resume_session"]:
			for idea in state["ideas"]:
				idea["confirmed"] = True
		# What Lumi may cite, so the page links each citation to its document.
		course_doc = frappe.get_doc("LMS Course", course)
		state["cite_sources"] = course_plan.cites_sources(course_doc)
		state["documents"] = material.documents(course_doc)
	return state


# A lesson left unfinished opens where it was for this long: a page loaded again, or a break.
# After that the thread is cold, and the lesson starts again from its start screen.
RESUME_FOR = 24 * 60 * 60


def _conversation_to_resume(evidence: "LMSLessonEvidence | None", member: str) -> str | None:
	"""The learner's unfinished conversation with Lumi, when they left it a short while ago: a
	first run, or a finished lesson gone through again with key ideas still to confirm. Its
	confirmed key ideas are kept as they are confirmed, so opening it again loses nothing."""
	if not evidence or not evidence.flow_session:
		return None
	going_through_again = evidence.status == "Graded" and ideas.unconfirmed(evidence.name)
	if evidence.status != "Recorded" and not going_through_again:
		return None
	last_used = frappe.db.get_value(
		"Flow Session", {"name": evidence.flow_session, "owner": member}, "modified"
	)
	if not last_used or time_diff_in_seconds(now_datetime(), last_used) > RESUME_FOR:
		return None
	return evidence.flow_session


def learner_view(kind: str, data: dict) -> dict:
	"""The block without what would give its answers away."""
	if kind == "scenario":
		return {**data, "choices": [{"text": c.get("text")} for c in data.get("choices") or []]}
	if kind == "roleplay":
		return {
			key: data.get(key)
			for key in ("cast", "character", "character_role", "setting", "learner_task", "pass_mark")
		} | {
			"criteria": [c.get("criterion") for c in data.get("rubric") or []],
			"exchanges": conversation.roleplay_reply_cap(data),
		}
	return data


def learner_content(content: str | None) -> str | None:
	"""A lesson's Editor.js content as a learner may read it: each AI block without its answers."""
	try:
		data = json.loads(content or "")
	except (TypeError, ValueError):
		return content
	blocks = data.get("blocks") if isinstance(data, dict) else None
	hidden = [b for b in blocks or [] if isinstance(b, dict) and b.get("type") in SCORED_KINDS]
	for block in hidden:
		block["data"] = learner_view(block["type"], block.get("data") or {})
	return json.dumps(data, ensure_ascii=False) if hidden else content


def _checklist(doc: "LMSLessonEvidence", key_ideas: list[dict]) -> list[dict]:
	"""Each key idea with whether it is covered, and its notes and source for the learner to read."""
	state = ideas.progress(doc)
	return [
		{
			"idea": idea["idea"],
			"heading": idea["heading"],
			"body": idea.get("body") or "",
			"source": idea.get("source") or "",
			**{k: bool(state.get(idea["idea"], {}).get(k)) for k in ("confirmed", "taught")},
		}
		for idea in key_ideas
	]


def _evidence_view(evidence: "LMSLessonEvidence") -> dict:
	return {
		"name": evidence.name,
		"status": evidence.status,
		"score": evidence.score,
		"passed": evidence.passed,
		"feedback": evidence.feedback,
		"criteria": json.loads(evidence.criteria or "[]"),
		"response": json.loads(evidence.response or "{}"),
		"flow_session": evidence.flow_session,
		"grading_stalled": _grading_stalled(evidence),
	}


# Doing the lesson


def submit_scenario(lesson: str, choice: int) -> dict:
	course, kind, data = _lesson(lesson)
	_require_kind(kind, "scenario")
	enrollment = get_enrollment(course)
	choices = data.get("choices") or []
	choice = cint(choice)
	if not 0 <= choice < len(choices):
		frappe.throw(_("Pick one of the choices."), title=_("Invalid Answer"))
	correct = bool(choices[choice].get("correct"))
	result = {
		"score": 100 if correct else 0,
		"passed": int(correct),
		"feedback": choices[choice].get("explanation"),
		"correct_choice": next((i for i, c in enumerate(choices) if c.get("correct")), None),
	}
	# The first answer counts. Trying again afterwards is practice: the right choice is shown
	# with the first result, so a second answer proves nothing.
	if (evidence := _evidence(enrollment.name, lesson)) and evidence.status == "Graded":
		return result | {"course": refresh_enrollment(enrollment.name)}
	evidence = _save_evidence(
		enrollment,
		lesson,
		kind,
		status="Graded",
		score=result["score"],
		passed=result["passed"],
		response={"choice": choice},
		feedback=result["feedback"],
	)
	_lesson_finished(evidence)
	return result | {"course": refresh_enrollment(enrollment.name)}


def prepare_conversation(lesson: str, poll: bool = False) -> dict:
	"""Open the lesson with Lumi or the role-play while the learner reads its start screen. A poll
	only reads: one that lands after Start took the session must not open another."""
	course, kind, data = _lesson(lesson)
	if kind not in ("lumi", "roleplay"):
		frappe.throw(_("Only a lesson with Lumi or a role-play starts a conversation."))
	enrollment = get_enrollment(course)
	if poll:
		name = openings.waiting(enrollment.name, lesson)
		return {"opening": conversation.opening(name) if name else None, "taken": not name}
	opener = _open_tutor if kind == "lumi" else _open_roleplay
	name = openings.prepared(enrollment.name, lesson, lambda: opener(enrollment, lesson, data))
	return {"opening": conversation.opening(name)}


def start_teaching(lesson: str, mode: str | None = None) -> str:
	course, kind, data = _lesson(lesson)
	_require_kind(kind, "lumi")
	enrollment = get_enrollment(course)
	title = frappe.db.get_value("Course Lesson", lesson, "title")
	evidence = _evidence(enrollment.name, lesson)
	taken_before = bool(evidence and evidence.status == "Graded")
	# Built once at most: a brief searches the course material, and Start needs it only when no
	# session waits, first to look for one the cache lost and then to open a new one.
	brief = cache(lambda: _tutor_brief(enrollment, lesson, taken_before=taken_before))
	session = (
		openings.take(enrollment.name, lesson, setup.TUTOR, title, brief)
		or conversation.open_tutor(title, enrollment.member, brief()).name
	)
	frappe.db.set_value("LMS Enrollment", enrollment.name, "tutor_persona", characters.TUTOR_NAME)
	telemetry.ai_lesson_started(enrollment, "lumi", mode=mode, again=taken_before)
	_renew_memory(enrollment.name)
	if taken_before:
		# Gone through again after it was finished: a fresh run, with its key ideas from nothing,
		# and what it misses is what the next check looks at. The lesson stays done and the
		# course's pass stands: nothing graded changes, and a learner brushing up must not show
		# as not passed. What they told Lumi stays too.
		evidence = _save_evidence(enrollment, lesson, kind, flow_session=session)
		evidence.db_set("idea_state", None, update_modified=False)
		return session
	# A lesson left before it was finished counts for nothing: the new conversation starts
	# clean, key ideas unticked.
	evidence = _save_evidence(enrollment, lesson, kind, status="Recorded", flow_session=session, passed=0)
	ideas.forget_confirmations(evidence.name)
	return session


def start_roleplay(lesson: str, mode: str | None = None) -> str:
	course, kind, data = _lesson(lesson)
	_require_kind(kind, "roleplay")
	enrollment = get_enrollment(course)
	title = frappe.db.get_value("Course Lesson", lesson, "title")
	brief = cache(lambda: _roleplay_brief(enrollment, data))
	session = (
		openings.take(enrollment.name, lesson, setup.ROLE_PLAY, title, brief)
		or conversation.learner_session(setup.ROLE_PLAY, title, enrollment.member, brief()).name
	)
	_renew_memory(enrollment.name)
	# A graded role-play taken again keeps its grade until the new attempt is graded, so starting
	# over and walking away cannot take a low score out of the course score.
	evidence = _evidence(enrollment.name, lesson)
	telemetry.ai_lesson_started(
		enrollment, "roleplay", mode=mode, again=bool(evidence and evidence.status == "Graded")
	)
	if evidence and _holds_grade(evidence):
		# Not "Grading", which a grader that died leaves behind: nothing grades the new attempt yet.
		_save_evidence(enrollment, lesson, kind, status="Graded", flow_session=session)
	else:
		_save_evidence(enrollment, lesson, kind, status="Recorded", flow_session=session, passed=0)
	return session


def _renew_memory(enrollment: str) -> None:
	"""A lesson begins: what the learner told Lumi is kept for seven more days from now."""
	situations.touch(enrollment)
	about_learner.remember(enrollment, None)


def _open_tutor(enrollment: "LMSEnrollment", lesson: str, data: dict) -> Document:
	title = frappe.db.get_value("Course Lesson", lesson, "title")
	return conversation.open_tutor(title, enrollment.member, _tutor_brief(enrollment, lesson))


def _tutor_brief(enrollment: "LMSEnrollment", lesson: str, taken_before: bool = False) -> str:
	return conversation.tutor_brief(
		frappe.get_doc("LMS Course", enrollment.course),
		enrollment.member,
		learner.lesson_key_ideas(lesson, enrollment.course),
		_practice_tests(enrollment.course),
		situations.recall(enrollment),
		about_learner.recall(enrollment.member),
		taken_before=taken_before,
	)


def _open_roleplay(enrollment: "LMSEnrollment", lesson: str, data: dict) -> Document:
	return conversation.learner_session(
		setup.ROLE_PLAY,
		frappe.db.get_value("Course Lesson", lesson, "title"),
		enrollment.member,
		_roleplay_brief(enrollment, data),
	)


def _roleplay_brief(enrollment: "LMSEnrollment", data: dict) -> str:
	return conversation.roleplay_brief(data, situations.recall(enrollment))


def _practice_tests(course: str) -> dict:
	"""What the course's role-plays and checks ask, so Lumi teaches it first."""
	outline = learner.Outline(course)
	roleplays = [
		outline.block(lesson, "roleplay")[1] for lesson, kind in outline.ai_lessons() if kind == "roleplay"
	]
	questions = [question for quiz in outline.quizzes() for question in _quiz_questions(quiz)]
	return conversation.practice_tests(roleplays, questions)


def _quiz_questions(quiz: str) -> list[dict]:
	"""A quiz's choice questions in the plan's own shape: question, options, answer_index."""
	rows = []
	names = frappe.get_all("LMS Quiz Question", filters={"parent": quiz}, pluck="question", order_by="idx")
	fields = ["name", "question"] + [f"{key}_{i}" for i in range(1, 11) for key in ("option", "is_correct")]
	found = {
		q.name: q for q in frappe.get_all("LMS Question", filters={"name": ("in", names)}, fields=fields)
	}
	for question in (found[name] for name in names if name in found):
		options = [question.get(f"option_{i}") for i in range(1, 11) if question.get(f"option_{i}")]
		answer = next((i - 1 for i in range(1, 11) if question.get(f"is_correct_{i}")), -1)
		rows.append(
			{
				"question": frappe.utils.strip_html(question.question),
				"options": options,
				"answer_index": answer,
			}
		)
	return rows


def finish_teaching(evidence_name: str, summary: str) -> None:
	"""Lumi's finish_teaching tool: the lesson with Lumi is done."""
	evidence = frappe.get_doc(EVIDENCE, evidence_name)
	evidence.update({"status": "Graded", "passed": 1, "score": None, "feedback": summary})
	# nosemgrep: lms-unjustified-ignore-permissions - the tutor's tool call records the learner's own lesson as done
	evidence.save(ignore_permissions=True)
	_lesson_finished(evidence)
	_announce_graded(evidence)


def finish_roleplay(lesson: str) -> None:
	"""Send the role-play's transcript to the grader."""
	from frappe.flow.lib.session import new_session

	course, kind, data = _lesson(lesson)
	_require_kind(kind, "roleplay")
	enrollment = get_enrollment(course)
	evidence = _evidence(enrollment.name, lesson)
	if not evidence or not evidence.flow_session:
		frappe.throw(_("Start the role-play first."), title=_("Not Started"))
	transcript = conversation.transcript(evidence.flow_session)
	if not any(turn["speaker"] == "Learner" for turn in transcript):
		frappe.throw(
			_("Reply to the character at least once, then finish."), title=_("Nothing to Review Yet")
		)
	# Locked, so of two finishes at once the second sees that the first sent it.
	evidence = frappe.get_doc(EVIDENCE, evidence.name, for_update=True)
	if evidence.status == "Grading" and not _grading_stalled(evidence):
		frappe.throw(_("This role-play is being graded. Wait for the result."), title=_("Being Graded"))
	graded = json.loads(evidence.response or "{}").get("transcript")
	if evidence.status == "Graded" and graded == transcript:
		frappe.throw(_("This role-play is graded. Start it again to try again."), title=_("Already Graded"))
	frappe.db.set_value(
		EVIDENCE, evidence.name, {"status": "Grading", "response": json.dumps({"transcript": transcript})}
	)
	# Grading runs as the system.
	with acting_as("Administrator"):
		if not frappe.db.exists("Flow Agent", setup.GRADER):
			setup.ensure_agents()
		grader = new_session(
			setup.GRADER, title=GRADER_TITLE.format(evidence.name), approval_mode="Auto-approve"
		)
		grader.chat(
			json.dumps(
				{
					"evidence": evidence.name,
					"brief": {
						k: data.get(k) for k in ("character", "character_role", "setting", "learner_task")
					},
					"rubric": data.get("rubric"),
					"pass_mark": data.get("pass_mark") or DEFAULT_PASS_MARK,
					"transcript": transcript,
				}
			)
		)


def record_grade(evidence_name: str, score: int, criteria: list, feedback: str) -> None:
	"""The grader's verdict on a role-play. The pass mark the course set decides, not the grader."""
	evidence = frappe.get_doc(EVIDENCE, evidence_name)
	data = learner.ai_block(evidence.lesson, "roleplay")
	score = max(0, min(100, cint(score)))
	evidence.update(
		{
			"status": "Graded",
			"score": score,
			"passed": int(score >= cint(data.get("pass_mark") or DEFAULT_PASS_MARK)),
			"criteria": json.dumps(criteria),
			"feedback": feedback,
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - the grader runs as the system and writes the learner's own evidence
	evidence.save(ignore_permissions=True)
	_lesson_finished(evidence)
	_announce_graded(evidence)


def _announce_graded(evidence: "LMSLessonEvidence") -> None:
	"""Tell the learner's page the lesson has its result, so its steps and Finish catch up."""
	frappe.publish_realtime(
		"lms_lesson_graded",
		{"lesson": evidence.lesson, "course": evidence.course, "evidence": evidence.name},
		user=evidence.member,
		after_commit=True,
	)


def _lesson_finished(evidence: "LMSLessonEvidence") -> None:
	"""Mark the lesson complete for its learner, as if they had pressed Next, then recount."""
	# Progress is recorded as the learner it belongs to.
	with acting_as(evidence.member):
		save_progress(evidence.lesson, evidence.course)
	refresh_enrollment(evidence.enrollment)
	_report_finished(evidence)


def _report_finished(evidence: "LMSLessonEvidence") -> None:
	"""How the lesson went, as numbers, for product events: never what the learner said."""
	if not telemetry.tracking():
		return
	enrollment = frappe.db.get_value(
		"LMS Enrollment", evidence.enrollment, ["course", "member_type"], as_dict=True
	)
	if not enrollment or evidence.kind not in ("lumi", "roleplay", "scenario"):
		return
	properties = {}
	if evidence.kind == "lumi":
		checklist = _checklist(evidence, learner.lesson_key_ideas(evidence.lesson, evidence.course))
		properties = {
			"key_ideas": len(checklist),
			"key_ideas_shown": sum(1 for idea in checklist if idea["confirmed"]),
		}
	elif evidence.kind == "roleplay":
		points = len(learner.ai_block(evidence.lesson, "roleplay").get("rubric") or [])
		covered = conversation.covered_points(evidence.flow_session) if evidence.flow_session else []
		properties = {"score": cint(evidence.score), "points": points, "points_covered": len(covered)}
	if evidence.flow_session:
		# Whether learners would rather speak or type, and how long a lesson takes them.
		properties.update(conversation.reply_counts(evidence.flow_session))
		started = frappe.db.get_value("Flow Session", evidence.flow_session, "creation")
		properties["minutes"] = round(time_diff_in_seconds(now_datetime(), started) / 60) if started else None
	telemetry.ai_lesson_finished(enrollment, evidence, **properties)


# The course as a whole


def refresh_enrollment(enrollment_name: str) -> dict:
	"""Recompute the learner's score and whether they passed, from their lessons and quizzes."""
	enrollment = frappe.get_doc("LMS Enrollment", enrollment_name)
	course = frappe.get_cached_value(
		"LMS Course", enrollment.course, [*PASSING_RULES, "acknowledgement_text"], as_dict=True
	)
	scores = _scores(enrollment)
	score = round(sum(scores) / len(scores)) if scores else 0
	requirements = {
		"lessons": cint(enrollment.progress) >= 100,
		"score": not course.require_passing_score or score >= flt(course.passing_score),
		"acknowledgement": not course.require_acknowledgement or bool(enrollment.acknowledged_on),
		"sign_off": not course.require_sign_off or bool(enrollment.signed_off_by),
	}
	passed = all(requirements.values())
	started = enrollment.started_on or (
		now_datetime() if frappe.db.exists(EVIDENCE, {"enrollment": enrollment.name}) else None
	)
	values = {
		"score": score,
		"started_on": started,
		"passed_on": (enrollment.passed_on or now_datetime()) if passed else None,
	}
	update_enrollment(enrollment.name, values)
	if passed and not enrollment.passed_on:
		telemetry.ai_course_passed(enrollment, score)
	return {
		"status": "Passed" if passed else ("In Progress" if started else "Not Started"),
		"progress": cint(enrollment.progress),
		"score": score,
		"requirements": requirements,
		"acknowledgement_text": course.acknowledgement_text,
		"due_date": enrollment.due_date,
	}


def _scores(enrollment: "LMSEnrollment") -> list[float]:
	"""Every graded scenario and role-play, and each of the course's quizzes at its best attempt."""
	scores = [flt(score) for score in _graded({"enrollment": enrollment.name}, "score")]
	for quiz in _course_quizzes(enrollment.course):
		attempts = frappe.get_all(
			"LMS Quiz Submission", filters={"quiz": quiz, "member": enrollment.member}, pluck="percentage"
		)
		if attempts:
			scores.append(max(flt(p) for p in attempts))
	return scores


def scored_members(course: str) -> set[str]:
	"""Who has something scored in the course: a graded scenario or role-play, or a quiz attempt.
	A learner who only talked with Lumi has a score of 0 that is no score at all."""
	members = set(_graded({"course": course}, "member"))
	if quizzes := _course_quizzes(course):
		members.update(
			frappe.get_all(
				"LMS Quiz Submission", filters={"quiz": ("in", quizzes)}, pluck="member", distinct=True
			)
		)
	return members


def _graded(filters: dict, field: str) -> list:
	"""`field` of each scenario and role-play result that holds a grade."""
	rows = frappe.get_all(
		EVIDENCE,
		filters={**filters, "kind": ("in", SCORED_KINDS), "status": ("in", ("Graded", "Grading"))},
		fields=[field, "status", "criteria"],
	)
	return [row[field] for row in rows if _holds_grade(row)]


def _grading_stalled(evidence: "LMSLessonEvidence") -> bool:
	"""The grader has not answered in time, so the learner may send the role-play again."""
	return (
		evidence.status == "Grading"
		and time_diff_in_seconds(now_datetime(), evidence.modified) >= GRADING_FOR
	)


def _holds_grade(evidence: "LMSLessonEvidence | frappe._dict") -> bool:
	"""Graded, or a graded role-play taken again and being graded: it keeps its last grade (the
	criteria record_grade wrote) until the new one is recorded."""
	return evidence.status == "Graded" or (evidence.status == "Grading" and bool(evidence.criteria))


def _course_quizzes(course: str) -> list[str]:
	return learner.Outline(course).quizzes()


def acknowledge(course: str) -> dict:
	enrollment = get_enrollment(course)
	if cint(enrollment.progress) < 100:
		frappe.throw(
			_("Finish every lesson before you confirm you understand the course."),
			title=_("Lessons Not Done"),
		)
	frappe.db.set_value("LMS Enrollment", enrollment.name, "acknowledged_on", now_datetime())
	telemetry.ai_course_acknowledged(enrollment)
	return refresh_enrollment(enrollment.name)


def sign_off(enrollment_name: str) -> dict:
	"""Someone who runs the course confirms they checked it with the learner in person."""
	frappe.db.set_value("LMS Enrollment", enrollment_name, "signed_off_by", frappe.session.user)
	return refresh_enrollment(enrollment_name)


# Instructors


def reset(enrollment_name: str) -> None:
	"""Start an enrollment over: its lesson results, progress and opening conversations."""
	# Locked first, as every writer of the learner's results does.
	enrollment = frappe.get_doc("LMS Enrollment", enrollment_name, for_update=True)
	frappe.db.delete(EVIDENCE, {"enrollment": enrollment.name})
	frappe.db.delete("LMS Course Progress", {"course": enrollment.course, "member": enrollment.member})
	delete_attempts(_course_quizzes(enrollment.course), enrollment.member)
	openings.forget(enrollment.name)
	update_enrollment(
		enrollment.name,
		{
			"progress": 0,
			"current_lesson": None,
			"score": 0,
			"started_on": None,
			"passed_on": None,
			"acknowledged_on": None,
			"signed_off_by": None,
			"learner_situations": None,
			"learner_situations_on": None,
			"learner_about": None,
			"learner_about_on": None,
		},
	)


def reset_lesson(enrollment_name: str, lesson: str) -> None:
	"""Start one lesson over for a learner: its result, its progress and, for a check, its quiz
	attempts. The Finish lesson goes with it, since the course is no longer complete."""
	enrollment = frappe.get_doc("LMS Enrollment", enrollment_name, for_update=True)
	if frappe.db.get_value("Course Lesson", lesson, "course") != enrollment.course:
		frappe.throw(_("This lesson is not part of the course."), title=_("Wrong Lesson"))
	frappe.db.delete(EVIDENCE, {"enrollment": enrollment.name, "lesson": lesson})
	if quiz := learner.Outline(enrollment.course).quiz(lesson):
		delete_attempts([quiz], enrollment.member)
	openings.forget(enrollment.name)
	# What they told Lumi goes too: a lesson an instructor starts over must not recall their
	# earlier answers. A learner who takes a lesson again keeps them.
	frappe.db.set_value(
		"LMS Enrollment",
		enrollment.name,
		{
			"learner_situations": None,
			"learner_situations_on": None,
			"learner_about": None,
			"learner_about_on": None,
		},
	)
	_undo_lesson(enrollment, lesson)


def _undo_lesson(enrollment: "LMSEnrollment", lesson: str) -> None:
	"""The lesson no longer counts as done, nor does the Finish lesson, since the course is no
	longer complete. The recount then decides afresh whether they still pass."""
	finish = learner.Outline(enrollment.course).finish()
	lessons = [lesson, *([finish] if finish else [])]
	frappe.db.delete("LMS Course Progress", {"member": enrollment.member, "lesson": ("in", lessons)})
	progress = get_course_progress(enrollment.course, enrollment.member)
	update_enrollment(enrollment.name, {"progress": progress, "passed_on": None, "current_lesson": lesson})
	refresh_enrollment(enrollment.name)


def publish(course: str) -> None:
	"""Publish the course. Who may join is the course's own Self enrollment setting."""
	doc = frappe.get_doc("LMS Course", course)
	if not learner.course_ai_lessons(course):
		frappe.throw(_("Build the plan before you publish it."), title=_("No Plan Yet"))
	doc.published = 1
	doc.published_on = doc.published_on or getdate()
	doc.save()


# Evidence


def _evidence(enrollment: str, lesson: str) -> "LMSLessonEvidence | None":
	name = frappe.db.get_value(EVIDENCE, {"enrollment": enrollment, "lesson": lesson})
	return frappe.get_doc(EVIDENCE, name) if name else None


def _is_done(evidence: "LMSLessonEvidence | None") -> bool:
	return bool(evidence) and evidence.status == "Graded"


def _save_evidence(enrollment: "LMSEnrollment", lesson: str, kind: str, **values: Any) -> "LMSLessonEvidence":
	# Two requests at once (a double click on Start) wait here for each other, so the second
	# finds the row the first made instead of making another.
	frappe.db.get_value("LMS Enrollment", enrollment.name, "name", for_update=True)
	doc = _evidence(enrollment.name, lesson) or frappe.new_doc(EVIDENCE)
	doc.update(
		{
			"enrollment": enrollment.name,
			"course": enrollment.course,
			"lesson": lesson,
			"member": enrollment.member,
			"kind": kind,
			**{k: (json.dumps(v) if k == "response" else v) for k, v in values.items()},
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - evidence is the system's record of the learner's own session
	doc.save(ignore_permissions=True)
	return doc


def ai_lesson_done(lesson: str, member: str) -> bool:
	"""Whether the lesson's AI part has its result, which completing the lesson waits for. A lesson
	without one has nothing to wait for."""
	if learner.is_finish(lesson):
		course = frappe.db.get_value("Course Lesson", lesson, "course")
		return _rest_complete(learner.Outline(course), lesson, member)
	if not learner.lesson_kind(lesson):
		return True
	return bool(frappe.db.exists(EVIDENCE, {"lesson": lesson, "member": member, "status": "Graded"}))


def _rest_complete(outline: "Outline", finish: str, member: str) -> bool:
	"""Whether the learner completed every lesson of the course but its Finish."""
	others = [lesson.name for lesson in outline.lessons if lesson.name != finish]
	done = frappe.db.count(
		"LMS Course Progress",
		{"lesson": ("in", others or [""]), "member": member, "status": "Complete"},
	)
	return done >= len(others)


def _complete_finish(course: str, member: str) -> None:
	"""The Finish lesson completes the moment every other lesson is, never on a timer: it sums up
	the course, so it is only done once there is nothing left to do."""
	outline = learner.Outline(course)
	finish = outline.finish()
	if not finish or not _rest_complete(outline, finish, member):
		return
	if frappe.db.exists("LMS Course Progress", {"lesson": finish, "member": member, "status": "Complete"}):
		return

	# Progress is recorded as the learner it belongs to.
	with acting_as(member):
		save_progress(finish, course)


def learner_activity(doc: Document, method: str | None = None) -> None:
	"""doc_event on an enrollment's progress or a quiz submission: recount the learner's AI course.
	The recount's own write calls it once more, when it finds nothing left to change."""
	course = doc.get("course")
	if not course or not frappe.get_cached_value("LMS Course", course, "built_with_ai"):
		return
	if enrollment := frappe.db.get_value("LMS Enrollment", {"course": course, "member": doc.member}):
		refresh_enrollment(enrollment)
		_complete_finish(course, doc.member)


# How a learner is doing, lesson by lesson


def my_enrollment(course: str) -> str:
	return get_enrollment(course).name
