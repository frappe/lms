"""A learner taking a course built with AI: lessons with Lumi, scenarios and role-plays, filed by
lesson and enrollment, and whether the course counts as passed.

A lesson's AI part is one block: `lumi` teaches its key ideas, `scenario` asks one choice, and
`roleplay` is a conversation the grader scores. The check is an ordinary LMS Quiz. A lesson counts
as complete once its block has a result, through the same progress rows as any other lesson; the
course counts as passed once every lesson is complete and the course's own rules are met."""

import json
from functools import cache

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, now_datetime, time_diff_in_seconds

from lms.lms import telemetry
from lms.lms.ai import (
	about_learner,
	characters,
	conversation,
	course_plan,
	ideas,
	learner,
	material,
	openings,
	quiz_pick,
	setup,
	situations,
)

EVIDENCE = learner.LESSON_EVIDENCE
SCORED_KINDS = ("scenario", "roleplay")
DEFAULT_PASS_MARK = 70
# The grader's session is named for the one role-play result it may grade.
GRADER_TITLE = "Grade {0}"


# Enrollment


def get_enrollment(course: str, member: str | None = None):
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
	from lms.lms.permissions import get_locked_lessons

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


def _conversation_to_resume(evidence, member: str) -> str | None:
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


def _checklist(doc, key_ideas: list[dict]) -> list[dict]:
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


def _evidence_view(evidence) -> dict:
	return {
		"name": evidence.name,
		"status": evidence.status,
		"score": evidence.score,
		"passed": evidence.passed,
		"feedback": evidence.feedback,
		"criteria": json.loads(evidence.criteria or "[]"),
		"response": json.loads(evidence.response or "{}"),
		"flow_session": evidence.flow_session,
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
	if evidence and evidence.status == "Graded":
		_save_evidence(enrollment, lesson, kind, flow_session=session)
	else:
		_save_evidence(enrollment, lesson, kind, status="Recorded", flow_session=session, passed=0)
	return session


def _renew_memory(enrollment: str) -> None:
	"""A lesson begins: what the learner told Lumi is kept for seven more days from now."""
	situations.touch(enrollment)
	about_learner.remember(enrollment, None)


def _open_tutor(enrollment, lesson: str, data: dict):
	title = frappe.db.get_value("Course Lesson", lesson, "title")
	return conversation.open_tutor(title, enrollment.member, _tutor_brief(enrollment, lesson))


def _tutor_brief(enrollment, lesson: str, taken_before: bool = False) -> str:
	return conversation.tutor_brief(
		frappe.get_doc("LMS Course", enrollment.course),
		enrollment.member,
		learner.lesson_key_ideas(lesson, enrollment.course),
		_practice_tests(enrollment.course),
		situations.recall(enrollment),
		about_learner.recall(enrollment.member),
		taken_before=taken_before,
	)


def _open_roleplay(enrollment, lesson: str, data: dict):
	return conversation.learner_session(
		setup.ROLE_PLAY,
		frappe.db.get_value("Course Lesson", lesson, "title"),
		enrollment.member,
		_roleplay_brief(enrollment, data),
	)


def _roleplay_brief(enrollment, data: dict) -> str:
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
	for name in frappe.get_all("LMS Quiz Question", filters={"parent": quiz}, pluck="question"):
		question = frappe.get_doc("LMS Question", name)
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
	frappe.db.set_value(
		EVIDENCE, evidence.name, {"status": "Grading", "response": json.dumps({"transcript": transcript})}
	)
	member = frappe.session.user
	# nosemgrep: frappe-setuser - grading runs as the system; the learner is put back in finally
	frappe.set_user("Administrator")
	try:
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
	finally:
		# nosemgrep: frappe-setuser - restores the learner after a system step
		frappe.set_user(member)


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


def _announce_graded(evidence) -> None:
	"""Tell the learner's page the lesson has its result, so its steps and Finish catch up."""
	frappe.publish_realtime(
		"lms_lesson_graded",
		{"lesson": evidence.lesson, "course": evidence.course, "evidence": evidence.name},
		user=evidence.member,
		after_commit=True,
	)


def _lesson_finished(evidence) -> None:
	"""Mark the lesson complete for its learner, as if they had pressed Next, then recount."""
	from lms.lms.doctype.course_lesson.course_lesson import save_progress

	learner_user = evidence.member
	current = frappe.session.user
	if current != learner_user:
		# nosemgrep: frappe-setuser - progress is recorded as the learner it belongs to; put back in finally
		frappe.set_user(learner_user)
	try:
		save_progress(evidence.lesson, evidence.course)
	finally:
		if current != learner_user:
			# nosemgrep: frappe-setuser - restores the caller after recording the learner's progress
			frappe.set_user(current)
	refresh_enrollment(evidence.enrollment)
	_report_finished(evidence)


def _report_finished(evidence) -> None:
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
	course = frappe.get_doc("LMS Course", enrollment.course)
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
	if any(enrollment.get(k) != v for k, v in values.items()):
		frappe.db.set_value("LMS Enrollment", enrollment.name, values, update_modified=False)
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


def _scores(enrollment) -> list[float]:
	"""Every graded scenario and role-play, and each of the course's quizzes at its best attempt."""
	scores = [
		flt(score)
		for score in frappe.get_all(
			EVIDENCE,
			filters={"enrollment": enrollment.name, "kind": ("in", SCORED_KINDS), "status": "Graded"},
			pluck="score",
		)
	]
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
	members = set(
		frappe.get_all(
			EVIDENCE,
			filters={"course": course, "kind": ("in", SCORED_KINDS), "status": "Graded"},
			pluck="member",
			distinct=True,
		)
	)
	if quizzes := _course_quizzes(course):
		members.update(
			frappe.get_all(
				"LMS Quiz Submission", filters={"quiz": ("in", quizzes)}, pluck="member", distinct=True
			)
		)
	return members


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
	enrollment = frappe.get_doc("LMS Enrollment", enrollment_name)
	frappe.db.delete(EVIDENCE, {"enrollment": enrollment.name})
	frappe.db.delete("LMS Course Progress", {"course": enrollment.course, "member": enrollment.member})
	if quizzes := _course_quizzes(enrollment.course):
		frappe.db.delete("LMS Quiz Submission", {"quiz": ("in", quizzes), "member": enrollment.member})
	openings.forget(enrollment.name)
	frappe.db.set_value(
		"LMS Enrollment",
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
	enrollment = frappe.get_doc("LMS Enrollment", enrollment_name)
	if frappe.db.get_value("Course Lesson", lesson, "course") != enrollment.course:
		frappe.throw(_("This lesson is not part of the course."), title=_("Wrong Lesson"))
	frappe.db.delete(EVIDENCE, {"enrollment": enrollment.name, "lesson": lesson})
	if quiz := learner.Outline(enrollment.course).quiz(lesson):
		frappe.db.delete("LMS Quiz Submission", {"quiz": quiz, "member": enrollment.member})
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


def _undo_lesson(enrollment, lesson: str) -> None:
	"""The lesson no longer counts as done, nor does the Finish lesson, since the course is no
	longer complete. The recount then decides afresh whether they still pass."""
	from lms.lms.utils import get_course_progress

	finish = learner.Outline(enrollment.course).finish()
	lessons = [lesson, *([finish] if finish else [])]
	frappe.db.delete("LMS Course Progress", {"member": enrollment.member, "lesson": ("in", lessons)})
	progress = get_course_progress(enrollment.course, enrollment.member)
	frappe.db.set_value(
		"LMS Enrollment",
		enrollment.name,
		{"progress": progress, "passed_on": None, "current_lesson": lesson},
	)
	refresh_enrollment(enrollment.name)


def publish(course: str) -> None:
	"""Publish the course. Who may join is the course's own Self enrollment setting."""
	doc = frappe.get_doc("LMS Course", course)
	if not learner.course_ai_lessons(course):
		frappe.throw(_("Build the plan before you publish it."), title=_("No Plan Yet"))
	doc.published = 1
	doc.published_on = doc.published_on or getdate()
	doc.save()


def course_summary(course: str) -> dict:
	"""How far the course's learners are: the course dashboard's numbers."""
	from lms.lms.student_view import STAFF_MEMBER_TYPE

	rows = frappe.get_all(
		"LMS Enrollment",
		filters={"course": course, "member_type": ("!=", STAFF_MEMBER_TYPE)},
		fields=["name", "member", "progress", "score", "passed_on", "started_on", "due_date"],
	)
	today = getdate()
	members = scored_members(course)
	scored = [flt(row.score) for row in rows if row.member in members]
	return {
		"course": course,
		"enrolled": len(rows),
		"passed": sum(bool(row.passed_on) for row in rows),
		"in_progress": sum(bool(row.started_on) and not row.passed_on for row in rows),
		"not_started": sum(not row.started_on for row in rows),
		"overdue": sum(
			bool(row.due_date) and not row.passed_on and getdate(row.due_date) < today for row in rows
		),
		"average_score": round(sum(scored) / len(scored)) if scored else None,
	}


# Evidence


def _evidence(enrollment: str, lesson: str):
	name = frappe.db.get_value(EVIDENCE, {"enrollment": enrollment, "lesson": lesson})
	return frappe.get_doc(EVIDENCE, name) if name else None


def _is_done(evidence) -> bool:
	return bool(evidence) and evidence.status == "Graded"


def _save_evidence(enrollment, lesson: str, kind: str, **values):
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


def _rest_complete(outline, finish: str, member: str) -> bool:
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
	from lms.lms.doctype.course_lesson.course_lesson import save_progress

	current = frappe.session.user
	if current != member:
		# nosemgrep: frappe-setuser - progress is recorded as the learner it belongs to; put back in finally
		frappe.set_user(member)
	try:
		save_progress(finish, course)
	finally:
		if current != member:
			# nosemgrep: frappe-setuser - restores the caller after recording the learner's progress
			frappe.set_user(current)


def learner_activity(doc, method=None) -> None:
	"""doc_event on an enrollment's progress or a quiz submission: recount the learner's AI course.
	The recount writes with set_value, which fires no on_update, so it never calls itself."""
	course = doc.get("course")
	if not course or not frappe.db.get_value("LMS Course", course, "built_with_ai"):
		return
	if enrollment := frappe.db.get_value("LMS Enrollment", {"course": course, "member": doc.member}):
		refresh_enrollment(enrollment)
		_complete_finish(course, doc.member)


# How a learner is doing, lesson by lesson


def learner_summary(enrollment_name: str) -> dict:
	"""What the Finish lesson and the progress dialog show: each lesson's result, the score, what to
	work on, and which of the course's rules are met."""
	enrollment = frappe.get_doc("LMS Enrollment", enrollment_name)
	state = refresh_enrollment(enrollment.name)
	course = frappe.get_doc("LMS Course", enrollment.course)
	outline = learner.Outline(enrollment.course)
	results = {
		row.lesson: row
		for row in frappe.get_all(
			EVIDENCE,
			filters={"enrollment": enrollment.name},
			fields=["lesson", "status", "score", "passed", "feedback", "criteria", "response", "idea_state"],
		)
	}
	lessons = [_lesson_result(enrollment, outline, row, results.get(row.name)) for row in outline.lessons]
	lessons = [row for row in lessons if row]
	return {
		"enrollment": enrollment.name,
		"course": course.name,
		"course_title": course.title,
		"member": enrollment.member,
		"member_name": frappe.db.get_value("User", enrollment.member, "full_name"),
		**state,
		"passing_score": cint(course.passing_score) if course.require_passing_score else None,
		"require_acknowledgement": course.require_acknowledgement,
		"require_sign_off": course.require_sign_off,
		"acknowledged_on": enrollment.acknowledged_on,
		"signed_off_by": enrollment.signed_off_by,
		"done": sum(1 for row in lessons if row["done"]),
		"total": len(lessons),
		"last_active": _last_active(enrollment),
		"work_on": _work_on(enrollment),
		"lessons": lessons,
	}


def _lesson_result(enrollment, outline, lesson, evidence) -> dict | None:
	"""One lesson's line: its kind, whether it is done, its score and a short detail."""
	kind = outline.kind(lesson.name)
	quiz = None if kind else outline.quiz(lesson.name)
	if not kind and not quiz:
		return None
	row = {
		"name": lesson.name,
		"title": lesson.title,
		"number": lesson.number,
		"kind": kind or "quiz",
		"done": False,
		"score": None,
		"passed": None,
		"detail": "",
	}
	if quiz:
		return row | _quiz_result(quiz, enrollment.member)
	if kind == "lumi":
		ideas_all = outline.key_ideas(lesson.name)
		known = ideas.progress(evidence) if evidence else {}
		confirmed = sum(1 for idea in ideas_all if known.get(idea["idea"], {}).get("confirmed"))
		# A finished lesson had every idea understood, also while it is gone through again: the
		# new run starts its checklist from nothing, and must not read as a lesson half known.
		if evidence and evidence.status == "Graded":
			confirmed = len(ideas_all)
		row["detail"] = _("{0} of {1} key ideas").format(confirmed, len(ideas_all))
		row["confirmed"], row["total"] = confirmed, len(ideas_all)
	elif kind == "roleplay" and evidence:
		criteria = json.loads(evidence.criteria or "[]")
		met = sum(1 for c in criteria if cint(c.get("score")) >= DEFAULT_PASS_MARK)
		row["detail"] = _("{0} of {1} points").format(met, len(criteria)) if criteria else ""
		row["transcript"] = json.loads(evidence.response or "{}").get("transcript") or []
	if evidence:
		row.update(
			{
				"done": evidence.status == "Graded",
				"grading": evidence.status == "Grading",
				"started": True,
				"score": evidence.score if kind in SCORED_KINDS else None,
				"passed": evidence.passed,
				"feedback": evidence.feedback,
			}
		)
	return row


def _quiz_result(quiz: str, member: str) -> dict:
	attempts = frappe.get_all(
		"LMS Quiz Submission",
		filters={"quiz": quiz, "member": member},
		fields=["score", "score_out_of", "percentage", "passing_percentage"],
		order_by="percentage desc",
		limit=1,
	)
	if not attempts:
		return {"quiz": quiz}
	best = attempts[0]
	return {
		"quiz": quiz,
		"done": True,
		"started": True,
		"score": round(flt(best.percentage)),
		"passed": int(flt(best.percentage) >= flt(best.passing_percentage)),
		"detail": _("{0} of {1} right").format(cint(best.score), cint(best.score_out_of)),
	}


def _last_active(enrollment):
	def newest(doctype: str, filters: dict):
		rows = frappe.get_all(doctype, filters=filters, pluck="modified", order_by="modified desc", limit=1)
		return rows[0] if rows else None

	mine = {"course": enrollment.course, "member": enrollment.member}
	times = [
		newest(EVIDENCE, {"enrollment": enrollment.name}),
		newest("LMS Course Progress", mine),
		newest("LMS Quiz Submission", mine),
	]
	return max((t for t in times if t), default=None)


def _work_on(enrollment) -> str | None:
	"""The change the grader asked for in the learner's weakest role-play: the last sentence of
	its feedback, which is written as one thing to change."""
	rows = frappe.get_all(
		EVIDENCE,
		filters={"enrollment": enrollment.name, "kind": "roleplay", "status": "Graded"},
		fields=["score", "feedback"],
		order_by="score asc",
		limit=1,
	)
	if not rows or not rows[0].feedback or cint(rows[0].score) >= 100:
		return None
	sentences = [s.strip() for s in rows[0].feedback.replace("\n", " ").split(". ") if s.strip()]
	return sentences[-1].rstrip(".") + "." if sentences else None


def my_enrollment(course: str) -> str:
	return get_enrollment(course).name


def save_lesson_block(lesson: str, title: str | None, data: dict) -> None:
	"""An instructor's change to a lesson's AI part, from the Plan tab: its title and block data."""
	from lms.lms.ai.tools import MAX_KEY_IDEAS, MIN_KEY_IDEAS

	kind = learner.lesson_kind(lesson)
	if not kind:
		frappe.throw(_("This lesson has no AI part."), title=_("Not an AI Lesson"))
	if kind == "lumi":
		data["points"] = [p for p in data.get("points") or [] if (p.get("heading") or "").strip()]
		if len(data["points"]) < MIN_KEY_IDEAS:
			frappe.throw(
				_("A lesson with Lumi needs at least {0} key ideas.").format(MIN_KEY_IDEAS),
				title=_("Too Few Key Ideas"),
			)
		if len(data["points"]) > MAX_KEY_IDEAS:
			frappe.throw(
				_("A lesson with Lumi holds at most {0} key ideas.").format(MAX_KEY_IDEAS),
				title=_("Too Many Key Ideas"),
			)
	doc = frappe.get_doc("Course Lesson", lesson)
	content = json.loads(doc.content or "{}")
	for block in content.get("blocks") or []:
		if block.get("type") == kind:
			block["data"] = data
			break
	doc.content = json.dumps(content, ensure_ascii=False)
	if title and title.strip():
		doc.title = title.strip()
	doc.save()
	telemetry.ai_plan_lesson_edited(kind)


def remove_lesson(lesson: str) -> None:
	"""Take a lesson out of the plan, with the quiz drafted for it when nobody has taken it, and its
	minutes off the course's estimate. Finish stays: every course ends with it."""
	from lms.lms.ai.course_plan import delete_quiz
	from lms.lms.api import _delete_lesson

	course, chapter = frappe.db.get_value("Course Lesson", lesson, ["course", "chapter"])
	outline = learner.Outline(course)
	if outline.finish() == lesson:
		frappe.throw(
			_("Every course ends with Finish, so it cannot be removed."), title=_("Cannot Remove Lesson")
		)
	quiz = outline.quiz(lesson)
	drafted = quiz if quiz in course_plan.drafted_quizzes(course) else None
	estimate = cint(frappe.db.get_value("LMS Course", course, "estimated_minutes"))
	minutes = cint(outline.block(lesson)[1].get("minutes"))
	# The plan's check, taken or not: a taken quiz stays, but its minutes leave the estimate.
	if course_plan.plan_kind(outline, lesson) == "quiz" and not minutes:
		# A check's block keeps no minutes: it has what the plan's other lessons leave of the estimate.
		others = sum(
			cint(outline.block(row.name)[1].get("minutes")) for row in outline.lessons if row.name != lesson
		)
		minutes = max(0, estimate - others)
	kind = "quiz" if quiz else (learner.lesson_kind(lesson) or "lesson")
	_delete_lesson(lesson, chapter)
	telemetry.ai_plan_lesson_removed(kind)
	if drafted:
		delete_quiz(drafted)
	if minutes:
		frappe.db.set_value("LMS Course", course, "estimated_minutes", max(0, estimate - minutes))


def save_check(lesson: str, title: str, questions: int) -> None:
	"""Rename a check and set how many of its bank's questions each learner gets. The course keeps
	the number, so a rebuilt plan asks as many."""
	course = frappe.db.get_value("Course Lesson", lesson, "course")
	quiz = learner.Outline(course).quiz(lesson)
	if not quiz:
		frappe.throw(_("This lesson has no check."), title=_("Questions in the Check"))
	bank = frappe.db.count("LMS Quiz Question", {"parent": quiz})
	if not 1 <= questions <= bank:
		frappe.throw(_("Pick between 1 and {0} questions.").format(bank), title=_("Questions in the Check"))
	frappe.db.set_value("Course Lesson", lesson, "title", title)
	doc = frappe.get_doc("LMS Quiz", quiz)
	# At the bank's size the limit is off: everyone gets every question.
	doc.limit_questions_to = questions if questions < bank else 0
	# Saved as a document, so the quiz's total marks follow the new number. A quiz the plan drafted
	# for this course belongs to the system; any other quiz is saved as the caller may.
	drafted = doc.drafted_for_course == course
	# nosemgrep: lms-unjustified-ignore-permissions - only a quiz drafted for this course, whose builder the caller is
	doc.save(ignore_permissions=drafted)
	frappe.db.set_value("LMS Course", course, "check_questions", questions)
	telemetry.ai_plan_lesson_edited("quiz")
	# An attempt opened under the old number would be held to a pick of the wrong size.
	quiz_pick.forget(quiz)


def plan_lessons(course: str) -> list[dict]:
	"""The Overview tab's lessons: each with its kind, its block and, for a check, its quiz's
	numbers. A lesson the author added is kind lesson and own, whatever it holds: the Content tab
	changes it, and a rebuild keeps it."""
	from lms.lms.utils import get_lesson_icon

	rows = []
	outline = learner.Outline(course)
	for lesson in outline.lessons:
		made = course_plan.plan_kind(outline, lesson.name)
		kind = made if made in learner.AI_KINDS else None
		quiz = outline.quiz(lesson.name) if made == "quiz" else None
		row = {
			"name": lesson.name,
			"title": lesson.title,
			"number": lesson.number,
			"course": course,
			"kind": made or "lesson",
		}
		if not made:
			row["own"] = True
			row["video"] = get_lesson_icon(None, lesson.content) == "icon-youtube"
		if kind:
			row["data"] = outline.block(lesson.name, kind)[1]
		if quiz:
			details = frappe.db.get_value(
				"LMS Quiz", quiz, ["title", "passing_percentage", "limit_questions_to"], as_dict=True
			)
			total = frappe.db.count("LMS Quiz Question", {"parent": quiz})
			row["quiz"] = {
				"name": quiz,
				"questions": cint(details.limit_questions_to) or total,
				"bank": total,
				"passing_percentage": details.passing_percentage,
			}
		rows.append(row)
	return rows
