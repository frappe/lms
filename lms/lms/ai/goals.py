"""Learning goals: drafting them with AI, publishing them to people, and judging when someone is ready."""

import json
import re

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, now_datetime, today

from lms.lms.ai import (
	characters,
	ideas,
	learner,
	material,
	one_question,
	openings,
	owner,
	setup,
	situations,
)

PRACTICE_TYPES = ("Scenario", "Check", "Role-play")


# Drafting


UNTITLED = "Untitled skill"
# A course's placeholder title; the drafter names either one.
UNTITLED_TITLES = (UNTITLED, "Untitled course")
# Up to this many people are sent a skill inline; more go to a background job.
FAN_OUT_INLINE = 25


def create_goal(title: str | None, outcome: str | None = None, instructions: str | None = None) -> str:
	from frappe.flow.knowledge.knowledge import Knowledge

	goal = frappe.get_doc(
		{"doctype": "LMS Goal", "title": title or UNTITLED, "outcome": outcome, "instructions": instructions}
	).insert()
	goal.db_set("knowledge_base", Knowledge(f"Goal {goal.name}").name)
	return goal.name


def draft(goal_name: str) -> str:
	"""Ask the plan drafter for this goal's activities. Returns the Flow Session it works in."""
	from frappe.flow.lib.session import new_session

	goal = owner.get_doc(goal_name)
	if material.is_reading(goal.name):
		frappe.throw(
			_("Still reading your material. Build the plan once it's done."), title=_("Still Reading")
		)
	sources = _material_for(goal)
	if not sources and not (goal.outcome or "").strip():
		frappe.throw(
			_("Say what people should be able to do, or add your material, then build the plan."),
			title=_("Nothing to Build From"),
		)
	with owner.as_system():
		setup.ensure_agents()
	session = new_session(setup.PLAN_DRAFTER, title=goal.title, approval_mode="Auto-approve")
	goal.db_set({"status": "Drafting", "drafting_session": session.name, "draft_error": None})
	session.chat(
		"\n".join(
			[
				f"Goal: {goal.name}",
				f"Title: {goal.title if goal.title not in UNTITLED_TITLES else 'Not set; give it a short title.'}",
				f"The admin's request, in their words: {goal.outcome or 'Not given; infer it from the material.'}",
				f"Admin notes: {goal.instructions or 'None'}",
				"Plan for: the people who will take this, practising the situations they will face.",
				f"Starts with the Lumi tutor: {'Yes' if goal.tutor_first else 'No'}",
				f"Key ideas in the Lesson: {key_idea_count(goal)}",
				"",
				*material_lines(sources),
			]
		)
	)
	return session.name


# PLAN_DRAFTER looks for "Material: None" and builds from the outcome alone.
NO_MATERIAL = "None. Build from the admin's request alone."


def material_lines(sources: str) -> list[str]:
	return ["Material:", sources] if sources else [f"Material: {NO_MATERIAL}"]


DEFAULT_KEY_IDEAS = 7


def key_idea_count(goal) -> int:
	"""How many key ideas the admin wants the lesson to cover, kept to what one lesson can hold."""
	return min(max(cint(goal.key_ideas) or DEFAULT_KEY_IDEAS, 3), 12)


def cites_sources(goal) -> bool:
	"""A compliance skill asks people to follow a written policy, so Lumi names the source of
	each rule. Anywhere else a citation is noise: the learner knows Lumi, not the documents."""
	return bool(goal.proof_acknowledgement or goal.proof_sign_off or goal.recurrence == "Yearly")


def has_material(goal_name: str) -> bool:
	knowledge_base = owner.get_value(goal_name, "knowledge_base")
	return bool(
		knowledge_base
		and frappe.db.exists(
			"Flow Knowledge Source", {"knowledge_base": knowledge_base, "status": "Completed"}
		)
	)


# Each search round resends the whole conversation, which free model tiers cap per minute, so
# the drafter gets the material up front.
MATERIAL_LIMIT = 9000


def _material_for(goal) -> str:
	"""A fair share of every source, in reading order, so long material is covered end to end."""
	sources = frappe.get_all(
		"Flow Knowledge Source",
		filters={"knowledge_base": goal.knowledge_base, "status": "Completed"},
		fields=["name", "title"],
		order_by="creation asc",
	)
	if not sources:
		return ""
	share = MATERIAL_LIMIT // len(sources)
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


def apply_plan(goal_name: str, plan: dict) -> None:
	goal = frappe.get_doc("LMS Goal", goal_name)
	if goal.title == UNTITLED and plan.get("title"):
		goal.title = plan["title"]
	goal.learner_outcome = plan["outcome"]
	goal.acknowledgement_text = goal.acknowledgement_text or plan["acknowledgement_text"]
	goal.set("activities", [])
	for activity in plan["activities"]:
		content = {
			key: value
			for key, value in activity.items()
			if key not in ("activity_type", "title", "summary", "minutes") and value is not None
		}
		characters.name_cast(content)
		goal.append(
			"activities",
			{
				"activity_type": activity["activity_type"],
				"title": activity["title"],
				"summary": activity["summary"],
				"minutes": activity["minutes"],
				"content": json.dumps(content),
			},
		)
	goal.minutes = sum(cint(a["minutes"]) for a in plan["activities"])
	goal.status = "Ready"
	goal.draft_error = None
	# nosemgrep: lms-unjustified-ignore-permissions - the plan comes back from the Flow worker, which has no admin session; the admin asked for it
	goal.save(ignore_permissions=True)
	frappe.publish_realtime("lms_goal_drafted", {"goal": goal.name}, user=goal.owner)


def drafting_state(goal_name: str) -> dict:
	"""Whether the drafter is still working, and its error if it stopped without saving a plan."""
	from frappe.flow.lib.session import sync_with_retry

	goal = frappe._dict(
		status=owner.get_value(goal_name, "status"),
		drafting_session=owner.get_value(goal_name, "drafting_session"),
		draft_error=owner.get_value(goal_name, "draft_error"),
	)
	if goal.status == "Drafting" and goal.drafting_session:
		sync_with_retry(frappe.get_doc("Flow Session", goal.drafting_session))
		goal.status = owner.get_value(goal_name, "status")
	if goal.status == "Drafting" and goal.drafting_session:
		run = frappe.db.get_value(
			"Flow Run",
			{"session": goal.drafting_session},
			["status", "error"],
			as_dict=True,
			order_by="creation desc",
		)
		if run and run.status in ("Completed", "Failed", "Denied"):
			error = friendly_error(run.error) or _("The plan did not come through. Press Build again.")
			owner.set_value(goal_name, "status", "Draft")
			owner.set_value(goal_name, "draft_error", error)
			goal.status, goal.draft_error = "Draft", error
	return goal


def friendly_error(error: str | None) -> str | None:
	"""Model provider errors are long and technical; the ones people hit get a plain sentence."""
	if not error:
		return None
	text = error.lower()
	if "rate limit" in text or "429" in text:
		return _(
			"The AI is busy right now, because the free plan allows only so much each minute. Wait a minute, then try again."
		)
	if "401" in text or "api key" in text or "authentication" in text:
		return _("The AI provider rejected the key. Check the key in Flow Provider, then try again.")
	return _("The AI could not finish this time. Try again in a moment.")


# Publishing


def publish(goal_name: str) -> int:
	"""Publish a skill and send it to the people named for it. Returns how many newly got it; a
	skill open to everyone sends nothing and waits in each learner's list instead."""
	goal = frappe.get_doc("LMS Goal", goal_name)
	if not goal.activities:
		frappe.throw(_("Build the plan before you publish it."), title=_("No Plan Yet"))
	already = set(frappe.get_all("LMS Goal Assignment", {"goal": goal.name, "is_preview": 0}, pluck="member"))
	pending = [member for member in _audience(goal) if member not in already]
	goal.db_set({"status": "Published", "published_on": goal.published_on or now_datetime()})
	# Everyone on a large site is hundreds of rows and notifications: that work goes to a
	# background job, so publishing answers at once and nobody is left half-sent. One job per
	# skill at a time, so a second click while it waits does not send everyone twice.
	if len(pending) > FAN_OUT_INLINE:
		frappe.enqueue(
			_send_to,
			queue="long",
			job_id=f"lms-goal-publish-{goal.name}",
			deduplicate=True,
			enqueue_after_commit=True,
			goal_name=goal.name,
			members=pending,
			in_job=True,
		)
	else:
		_send_to(goal.name, pending)
	return len(pending)


def _send_to(goal_name: str, members: list[str], in_job: bool = False) -> None:
	"""Give each member an assignment and a notification. In the job each person is their own
	transaction and a failure is logged and skipped, so one bad address never takes the other
	three hundred down with it; the list is re-checked because it was made before the job ran."""
	goal = frappe.get_doc("LMS Goal", goal_name)
	for member in members:
		if in_job and frappe.db.exists(
			"LMS Goal Assignment", {"goal": goal.name, "member": member, "is_preview": 0}
		):
			continue
		try:
			# nosemgrep: lms-unjustified-ignore-permissions - publishing gives members an assignment they could not create for themselves
			frappe.get_doc(
				{
					"doctype": "LMS Goal Assignment",
					"goal": goal.name,
					"member": member,
					"due_date": goal.due_date,
				}
			).insert(ignore_permissions=True)
			_notify(goal, member)
			if in_job:
				frappe.db.commit()  # nosemgrep: each person is one unit of work in the job
		except Exception:
			if not in_job:
				raise
			frappe.db.rollback()
			frappe.log_error(title=f"Could not send {goal.name} to {member}")


def _audience(goal) -> list[str]:
	"""The people a publish sends the skill to: the ones named. A skill open to everyone is not
	pushed onto every account; it shows in each learner's Skills list and they join it when they
	start, so nobody is enrolled in something they never opened."""
	if goal.assign_everyone:
		return []
	return [row.user for row in goal.audience]


def _notify(goal, member: str) -> None:
	url = frappe.utils.get_url(f"/lms/my-learning/{goal.name}")
	due = (" " + _("Finish it by {0}.").format(frappe.format(goal.due_date, "Date"))) if goal.due_date else ""
	subject = _("Ready for you: {0}").format(goal.title)
	# nosemgrep: lms-unjustified-ignore-permissions - a notification for another user is always written by the system
	frappe.get_doc(
		{
			"doctype": "Notification Log",
			"for_user": member,
			"type": "Alert",
			"subject": subject,
			"email_content": _(
				"{0} takes about {1} minutes, and you can stop and pick up any time.{2}"
			).format(goal.title, goal.minutes or 10, due),
			"document_type": "LMS Goal",
			"document_name": goal.name,
			"link": f"/lms/my-learning/{goal.name}",
		}
	).insert(ignore_permissions=True)
	if not frappe.db.exists("Email Account", {"default_outgoing": 1, "enable_outgoing": 1}):
		return
	frappe.sendmail(
		recipients=[member],
		subject=subject,
		message=_(
			"<p><b>{0}</b> is ready for you. It takes about {1} minutes, and you can stop and pick up any time.{2}</p><p><a href='{3}'>Start now</a></p>"
		).format(goal.title, goal.minutes or 10, due, url),
		now=False,
	)


def start_preview(goal_name: str) -> str:
	"""A fresh assignment for the admin to try the goal as a learner, kept out of readiness."""
	user = frappe.session.user
	for name in frappe.get_all(
		"LMS Goal Assignment", filters={"goal": goal_name, "member": user, "is_preview": 1}, pluck="name"
	):
		frappe.db.delete("LMS Goal Evidence", {"assignment": name})
		# nosemgrep: lms-unjustified-ignore-permissions - previews are system records of the admin's own try-out
		frappe.delete_doc("LMS Goal Assignment", name, ignore_permissions=True)
	return (
		# nosemgrep: lms-unjustified-ignore-permissions - previews are system records of the admin's own try-out
		frappe.get_doc({"doctype": "LMS Goal Assignment", "goal": goal_name, "member": user, "is_preview": 1})
		.insert(ignore_permissions=True)
		.name
	)


# The learner's session


def documents(goal) -> list[str]:
	"""The names citations can point at: uploaded files, web pages, then linked courses."""
	return (
		list(json.loads(goal.source_files or "{}"))
		+ list(json.loads(goal.source_urls or "{}"))
		+ [row.document for row in goal.courses]
	)


def learner_state(assignment_name: str) -> dict:
	assignment = get_assignment(assignment_name)
	goal = frappe.get_doc("LMS Goal", assignment.goal)
	evidence = _evidence_by_index(assignment.name)
	return {
		"assignment": assignment.as_dict(),
		"goal": {
			"name": goal.name,
			"title": goal.title,
			"outcome": goal.learner_outcome,
			"minutes": goal.minutes,
			"tutor_first": goal.tutor_first,
			"documents": documents(goal),
			"cite_sources": cites_sources(goal),
			"due_date": goal.due_date,
			"proof_mastery": goal.proof_mastery,
			"mastery_threshold": goal.mastery_threshold,
			"proof_acknowledgement": goal.proof_acknowledgement,
			"acknowledgement_text": goal.acknowledgement_text,
			"proof_sign_off": goal.proof_sign_off,
			"proof_certificate": goal.proof_certificate,
		},
		"activities": [
			_learner_view(index, row, evidence.get(index)) for index, row in enumerate(goal.activities)
		],
		"ideas": ideas.learner_ideas(assignment, goal),
		"feedback_given": bool(frappe.db.exists("LMS Alpha Feedback", {"assignment": assignment.name})),
	}


ALPHA_FEEDBACK_KEYS = ("member", "goal", "assignment")


def save_alpha_feedback(assignment_name: str, values: dict) -> None:
	"""What a tester tells the Learning team on the finish page: one record per assignment,
	their own only, once they passed or tried every part, rewritten if they answer again."""
	assignment = get_assignment(assignment_name)
	if assignment.status != "Ready" and not _tried_everything(assignment):
		frappe.throw(_("Finish the skill first, then tell us how it went."), frappe.ValidationError)
	meta = frappe.get_meta("LMS Alpha Feedback")
	answers = {
		field: value
		for field, value in values.items()
		if field not in ALPHA_FEEDBACK_KEYS and meta.has_field(field)
	}
	try:
		_write_alpha_feedback(assignment, answers)
	except frappe.DuplicateEntryError:
		# Two submits raced for the first row; the second one updates it.
		_write_alpha_feedback(assignment, answers)


def _write_alpha_feedback(assignment, answers: dict) -> None:
	name = frappe.db.exists("LMS Alpha Feedback", {"assignment": assignment.name})
	doc = frappe.get_doc("LMS Alpha Feedback", name) if name else frappe.new_doc("LMS Alpha Feedback")
	doc.update({"member": assignment.member, "goal": assignment.goal, "assignment": assignment.name})
	doc.update(answers)
	# A learner has no role on this doctype; the assignment check above proves the feedback is
	# their own, and only the team can read it.
	# nosemgrep: lms-unjustified-ignore-permissions - the learner's own feedback, checked above
	doc.save(ignore_permissions=True)


def submit_activity(assignment_name: str, index: int, response: dict) -> dict:
	assignment = get_assignment(assignment_name)
	activity, content = _activity(assignment.goal, index)
	if activity.activity_type == "Lesson":
		result = {"score": None, "passed": 1}
	elif activity.activity_type == "Scenario":
		choice = cint(response.get("choice"))
		choices = content.get("choices") or []
		if not 0 <= choice < len(choices):
			frappe.throw(_("Pick one of the choices."), title=_("Invalid Answer"))
		correct = bool(choices[choice].get("correct"))
		result = {
			"score": 100 if correct else 0,
			"passed": int(correct),
			"feedback": choices[choice].get("explanation"),
			"correct_choice": next((i for i, c in enumerate(choices) if c.get("correct")), None),
		}
	elif activity.activity_type == "Check":
		bank = content.get("questions") or []
		selected = ideas.check_questions(assignment, index, bank)
		answers = response.get("answers") or []
		marks = [
			{
				"question": q,
				"correct": i < len(answers) and cint(answers[i]) == cint(bank[q].get("answer_index")),
				"answer_index": bank[q].get("answer_index"),
				"explanation": bank[q].get("explanation"),
				"source": bank[q].get("source"),
			}
			for i, q in enumerate(selected)
		]
		score = round(100 * sum(m["correct"] for m in marks) / len(marks)) if marks else 0
		result = {"score": score, "passed": int(score >= flt(_threshold(assignment.goal))), "marks": marks}
	else:
		frappe.throw(_("Role-plays are finished with finish_roleplay."), title=_("Wrong Activity"))
	_save_evidence(
		assignment,
		index,
		activity,
		status="Graded",
		score=result["score"],
		passed=result["passed"],
		response=response | {key: result[key] for key in ("marks",) if key in result},
		feedback=result.get("feedback"),
	)
	return result | {"state": refresh_assignment(assignment.name)}


def start_check(assignment_name: str, index: int, fresh: bool = False) -> list[dict]:
	"""The questions this learner answers in a check: every key idea once, extra ones on their weak
	spots. A retry picks again."""
	assignment = get_assignment(assignment_name)
	activity, content = _activity(assignment.goal, index)
	if activity.activity_type != "Check":
		frappe.throw(_("This activity is not a check."), title=_("Wrong Activity"))
	bank = content.get("questions") or []
	return [
		{"question": bank[q].get("question"), "options": bank[q].get("options")}
		for q in ideas.check_questions(assignment, index, bank, fresh=fresh)
	]


def prepare_conversation(assignment_name: str, index: int) -> dict:
	"""Open the lesson or role-play while the learner reads its start screen, so the opening is
	written before they press Start. Returns the opening once it is, for the page to ask for its
	voice ahead."""
	assignment = get_assignment(assignment_name)
	activity, content = _activity(assignment.goal, index)
	opener = {"Lesson": _open_lesson, "Role-play": _open_roleplay}.get(activity.activity_type)
	if not opener:
		frappe.throw(_("Only a lesson or a role-play starts a conversation."), title=_("Wrong Activity"))
	name = openings.prepared(assignment.name, index, lambda: opener(assignment, activity, content))
	return {"opening": _opening(name)}


def _opening(session_name: str) -> str | None:
	"""The first reply, once it is finished."""
	turns = _transcript(session_name)
	if frappe.db.exists("Flow Run", {"session": session_name, "status": "Running"}):
		return None
	replies = [turn["text"] for turn in turns if turn["speaker"] == "Character"]
	if not replies:
		return None
	return one_question.check_turn(session_name).get(replies[-1].strip(), replies[-1])


def start_roleplay(assignment_name: str, index: int) -> str:
	assignment = get_assignment(assignment_name)
	activity, content = _activity(assignment.goal, index)
	if activity.activity_type != "Role-play":
		frappe.throw(_("This activity is not a role-play."), title=_("Wrong Activity"))
	session = openings.take(assignment.name, index) or _open_roleplay(assignment, activity, content).name
	_save_evidence(assignment, index, activity, status="Recorded", flow_session=session, passed=0)
	return session


def _open_roleplay(assignment, activity, content: dict):
	from frappe.flow.lib.session import new_session

	session = new_session(setup.ROLE_PLAY, title=activity.title, approval_mode="Auto-approve")
	session.chat(_roleplay_brief(content, situations.recall(assignment)))
	return session


def start_teaching(assignment_name: str, index: int) -> str:
	"""Open a one-to-one teaching conversation with Lumi for the goal's lesson."""
	assignment = get_assignment(assignment_name)
	activity, content = _activity(assignment.goal, index)
	if activity.activity_type != "Lesson":
		frappe.throw(_("This activity is not a lesson."), title=_("Wrong Activity"))
	frappe.db.set_value("LMS Goal Assignment", assignment.name, "tutor_persona", characters.TUTOR_NAME)
	session = openings.take(assignment.name, index) or _open_lesson(assignment, activity, content).name
	# A lesson left before it was finished counts for nothing: the new conversation starts
	# clean, key ideas unticked. A finished lesson taken again stays finished.
	finished = frappe.db.get_value(
		"LMS Goal Evidence", {"assignment": assignment.name, "activity_index": index, "status": "Graded"}
	)
	if finished:
		_save_evidence(assignment, index, activity, flow_session=session)
	else:
		ideas.forget_confirmations(assignment.name)
		_save_evidence(assignment, index, activity, status="Recorded", flow_session=session, passed=0)
	return session


def _open_lesson(assignment, activity, content: dict):
	goal = frappe.get_doc("LMS Goal", assignment.goal)
	return open_tutor(
		goal,
		assignment.member,
		activity.title,
		ideas.key_ideas(goal),
		_practice_tests(goal),
		situations.recall(assignment),
	)


def open_tutor(
	goal, member: str, title: str, key_ideas: list[dict], practice: dict, their_situations: list[str]
):
	"""Open Lumi's teaching session with its brief. `goal` is a skill, or a course read through
	owner.View, so both answer to the same field names."""
	from frappe.flow.lib.session import new_session

	if not frappe.db.exists("Flow Agent", setup.TUTOR):
		# nosemgrep: frappe-setuser - agents are created as the system; the learner is put back in finally
		frappe.set_user("Administrator")
		try:
			setup.ensure_agents()
		finally:
			# nosemgrep: frappe-setuser - restores the learner after a system step
			frappe.set_user(member)
	passages = _idea_passages(goal, key_ideas)
	session = new_session(setup.TUTOR, title=title, approval_mode="Auto-approve")
	session.chat(
		"BRIEF\n"
		+ json.dumps(
			{
				"your_name": characters.TUTOR_NAME,
				"learner_first_name": (frappe.db.get_value("User", member, "first_name") or "").strip(),
				"they_need_to_be_able_to": goal.learner_outcome or goal.title,
				"has_material": has_material(goal.name),
				"cite_sources": cites_sources(goal),
				"their_situations": their_situations,
				"key_ideas": [
					{
						"idea": idea["idea"],
						"heading": idea["heading"],
						"body": idea["body"],
						"from_the_material": passages.get(idea["idea"], []),
					}
					for idea in key_ideas
				],
				"what_the_practice_after_this_tests": practice,
			}
		)
	)
	return session


# Each passage handed to Lumi with a key idea is cut to this many characters.
PASSAGE_CHARS = 900
PASSAGES_PER_IDEA = 2


def _idea_passages(goal, key_ideas: list[dict]) -> dict[int, list[str]]:
	"""What the material says for each key idea. Lumi searched for it mid-lesson, and every
	search made the learner wait, so it is found once per plan, before the lesson, and kept."""
	if not has_material(goal.name):
		return {}
	headings = "|".join(idea["heading"] or "" for idea in key_ideas)
	key = f"lms:idea-passages:{goal.name}:{goal.modified}:{frappe.generate_hash(headings, 10)}"
	found = frappe.cache.get_value(key)
	if found is None:
		from lms.lms.ai.tools import _search

		found = {}
		for idea in key_ideas:
			hits = _search(goal.knowledge_base, f"{idea['heading']}. {idea['body']}")[:PASSAGES_PER_IDEA]
			found[idea["idea"]] = [f"[{hit['source']}] {hit['content'][:PASSAGE_CHARS]}" for hit in hits]
		frappe.cache.set_value(key, found, expires_in_sec=7 * 24 * 60 * 60)
	return found


def _practice_tests(goal) -> dict:
	"""What the role-play and the check after the lesson ask of the learner, so the lesson
	teaches it first."""
	roleplays, questions = [], []
	for row in goal.activities:
		content = json.loads(row.content or "{}")
		if row.activity_type == "Role-play":
			roleplays.append(content)
		elif row.activity_type == "Check":
			questions += content.get("questions") or []
	return practice_tests(roleplays, questions)


def practice_tests(roleplays: list[dict], questions: list[dict]) -> dict:
	"""The role-plays' tasks and rubrics, and each check question with its answer."""
	tests: dict = {}
	if roleplays:
		tests["role_plays"] = [
			{
				"task": content.get("learner_task"),
				"graded_on": [f"{c.get('criterion')}: {c.get('good')}" for c in content.get("rubric") or []],
			}
			for content in roleplays
		]
	answered = [
		f"{q.get('question')} Answer: {q['options'][q['answer_index']]}"
		for q in questions
		if q.get("options") and 0 <= cint(q.get("answer_index")) < len(q["options"])
	]
	if answered:
		tests["check_questions"] = answered
	return tests


def finish_teaching(session_name: str, user: str, summary: str) -> None:
	if name := frappe.db.get_value("LMS Lesson Evidence", {"flow_session": session_name, "member": user}):
		from lms.lms.ai import course_learning

		return course_learning.finish_teaching(name, summary)
	name = frappe.db.get_value("LMS Goal Evidence", {"flow_session": session_name, "member": user})
	if not name:
		frappe.throw(_("This conversation is not a lesson."), frappe.PermissionError)
	evidence = frappe.get_doc("LMS Goal Evidence", name)
	evidence.update({"status": "Graded", "passed": 1, "score": None, "feedback": summary})
	# nosemgrep: lms-unjustified-ignore-permissions - the tutor's tool call records the learner's own lesson as done
	evidence.save(ignore_permissions=True)
	refresh_assignment(evidence.assignment)
	frappe.publish_realtime("lms_goal_evidence_graded", {"assignment": evidence.assignment}, user=user)


def finish_roleplay(assignment_name: str, index: int) -> None:
	from frappe.flow.lib.session import new_session

	assignment = get_assignment(assignment_name)
	activity, content = _activity(assignment.goal, index)
	name = frappe.db.get_value("LMS Goal Evidence", {"assignment": assignment.name, "activity_index": index})
	evidence = frappe.get_doc("LMS Goal Evidence", name) if name else None
	if not evidence or not evidence.flow_session:
		frappe.throw(_("Start the role-play first."), title=_("Not Started"))
	transcript = _transcript(evidence.flow_session)
	if not any(turn["speaker"] == "Learner" for turn in transcript):
		frappe.throw(
			_("Reply to the character at least once, then finish."), title=_("Nothing to Review Yet")
		)
	evidence.db_set({"status": "Grading", "response": json.dumps({"transcript": transcript})})
	learner = frappe.session.user
	# nosemgrep: frappe-setuser - grading runs as the system; the learner is put back in finally
	frappe.set_user("Administrator")
	try:
		if not frappe.db.exists("Flow Agent", setup.GRADER):
			setup.ensure_agents()
		grader = new_session(setup.GRADER, title=f"Grade {evidence.name}", approval_mode="Auto-approve")
		grader.chat(
			json.dumps(
				{
					"evidence": evidence.name,
					"brief": {
						k: content.get(k) for k in ("character", "character_role", "setting", "learner_task")
					},
					"rubric": content.get("rubric"),
					"pass_mark": content.get("pass_mark") or 70,
					"transcript": transcript,
				}
			)
		)
	finally:
		# nosemgrep: frappe-setuser - restores the learner after a system step
		frappe.set_user(learner)


def record_grade(evidence_name: str, score: int, passed: bool, criteria: list, feedback: str) -> None:
	if frappe.db.exists("LMS Lesson Evidence", evidence_name):
		from lms.lms.ai import course_learning

		return course_learning.record_grade(evidence_name, score, criteria, feedback)
	evidence = frappe.get_doc("LMS Goal Evidence", evidence_name)
	score = max(0, min(100, cint(score)))
	_row, content = _activity(evidence.goal, evidence.activity_index)
	evidence.update(
		{
			"status": "Graded",
			"score": score,
			# The admin's passing percentage decides, not the grader's own call.
			"passed": int(score >= cint(content.get("pass_mark") or 70)),
			"criteria": json.dumps(criteria),
			"feedback": feedback,
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - the grader runs as the system and writes the learner's own evidence
	evidence.save(ignore_permissions=True)
	refresh_assignment(evidence.assignment)
	frappe.publish_realtime(
		"lms_goal_evidence_graded",
		{"assignment": evidence.assignment, "evidence": evidence.name},
		user=evidence.member,
	)


def tutor_session(assignment_name: str) -> str:
	from frappe.flow.lib.session import new_session

	assignment = get_assignment(assignment_name)
	if assignment.tutor_session and frappe.db.exists("Flow Session", assignment.tutor_session):
		return assignment.tutor_session
	session = new_session(setup.QUERIES, title=assignment.goal_title, approval_mode="Auto-approve")
	frappe.db.set_value("LMS Goal Assignment", assignment.name, "tutor_session", session.name)
	return session.name


def acknowledge(assignment_name: str) -> dict:
	assignment = get_assignment(assignment_name)
	frappe.db.set_value("LMS Goal Assignment", assignment.name, "acknowledged_on", now_datetime())
	return refresh_assignment(assignment.name)


def refresh_assignment(assignment_name: str) -> dict:
	"""Recompute progress, mastery and status from the evidence."""
	assignment = frappe.get_doc("LMS Goal Assignment", assignment_name)
	goal = frappe.get_doc("LMS Goal", assignment.goal)
	evidence = _evidence_by_index(assignment.name)
	done = [i for i, row in enumerate(goal.activities) if _is_done(row, evidence.get(i))]
	scores = [
		flt(evidence[i].score)
		for i, row in enumerate(goal.activities)
		if row.activity_type in PRACTICE_TYPES and evidence.get(i) and evidence[i].status == "Graded"
	]
	total = len(goal.activities) or 1
	assignment.progress = round(100 * len(done) / total)
	assignment.score = round(sum(scores) / len(scores)) if scores else 0
	assignment.started_on = assignment.started_on or (now_datetime() if evidence else None)
	assignment.current_step = next(
		(i for i in range(len(goal.activities)) if i not in done), len(goal.activities)
	)
	requirements = {
		"activities": len(done) == len(goal.activities),
		"mastery": not goal.proof_mastery or assignment.score >= flt(goal.mastery_threshold),
		"acknowledgement": not goal.proof_acknowledgement or bool(assignment.acknowledged_on),
		"sign_off": not goal.proof_sign_off or bool(assignment.signed_off_by),
	}
	ready = all(requirements.values())
	assignment.status = "Ready" if ready else ("In Progress" if evidence else "Assigned")
	assignment.ready_on = (assignment.ready_on or now_datetime()) if ready else None
	# nosemgrep: lms-unjustified-ignore-permissions - readiness is computed by the system; learners cannot write their assignment
	assignment.save(ignore_permissions=True)
	return {
		"status": assignment.status,
		"progress": assignment.progress,
		"score": assignment.score,
		"current_step": assignment.current_step,
		"requirements": requirements,
	}


def get_assignment(name: str):
	assignment = frappe.get_doc("LMS Goal Assignment", name)
	if assignment.member != frappe.session.user:
		frappe.throw(_("This goal belongs to someone else's learning."), frappe.PermissionError)
	return assignment


# Readiness


def goal_readiness() -> list[dict]:
	return [
		skill_summary(goal)
		for goal in frappe.get_all(
			"LMS Goal",
			filters={"status": "Published"},
			pluck="name",
			order_by="published_on desc",
		)
	]


def skill_summary(goal_name: str) -> dict:
	"""How far a skill's people are, and where they struggle: one skill's dashboard."""
	goal = frappe.db.get_value("LMS Goal", goal_name, ["name", "title", "due_date", "status"], as_dict=True)
	assignments = frappe.get_all(
		"LMS Goal Assignment",
		filters={"goal": goal.name, "is_preview": 0},
		fields=["status", "due_date", "score"],
	)
	overdue = [
		a for a in assignments if a.status != "Ready" and a.due_date and getdate(a.due_date) < getdate()
	]
	scored = [flt(a.score) for a in assignments if a.status != "Assigned" and a.score]
	return {
		"goal": goal.name,
		"title": goal.title,
		"status": goal.status,
		"due_date": goal.due_date,
		"assigned": len(assignments),
		"ready": sum(a.status == "Ready" for a in assignments),
		"in_progress": sum(a.status == "In Progress" for a in assignments),
		"not_started": sum(a.status == "Assigned" for a in assignments),
		"overdue": len(overdue),
		"average_score": round(sum(scored) / len(scored)) if scored else None,
		"insight": _most_missed(goal.name),
		"insights": ideas.insights(goal.name),
	}


def _most_missed(goal_name: str) -> dict | None:
	"""The check question learners get wrong most often, and the source it comes from."""
	goal = frappe.get_doc("LMS Goal", goal_name)
	misses: dict[tuple[int, int], int] = {}
	attempts: dict[tuple[int, int], int] = {}
	for evidence in frappe.get_all(
		"LMS Goal Evidence",
		filters={"goal": goal_name, "activity_type": "Check", "activity_index": (">=", 0)},
		fields=["activity_index", "response"],
	):
		marks = (json.loads(evidence.response or "{}")).get("marks") or []
		for position, mark in enumerate(marks):
			key = (evidence.activity_index, cint(mark.get("question", position)))
			attempts[key] = attempts.get(key, 0) + 1
			misses[key] = misses.get(key, 0) + (0 if mark.get("correct") else 1)
	if not misses or not max(misses.values()):
		return None
	(activity_index, q), missed = max(misses.items(), key=lambda item: item[1])
	# Evidence outlives revisions: the check may have fewer questions now than when it was answered.
	if activity_index >= len(goal.activities):
		return None
	questions = json.loads(goal.activities[activity_index].content or "{}").get("questions", [])
	if q >= len(questions):
		return None
	question = questions[q]
	return {
		"question": question.get("question"),
		"source": question.get("source"),
		"missed": missed,
		"attempts": attempts[(activity_index, q)],
	}


def people(goal_name: str | None = None) -> list[dict]:
	filters = {"is_preview": 0}
	if goal_name:
		filters["goal"] = goal_name
	rows = frappe.get_all(
		"LMS Goal Assignment",
		filters=filters,
		fields=[
			"name",
			"member",
			"member_name",
			"goal",
			"goal_title",
			"status",
			"due_date",
			"progress",
			"score",
			"ready_on",
			"creation",
		],
		order_by="status desc, member_name asc",
	)
	for row in rows:
		row.overdue = bool(row.due_date and row.status != "Ready" and getdate(row.due_date) < getdate())
	return rows


def evidence_for(assignment_name: str) -> list[dict]:
	return frappe.get_all(
		"LMS Goal Evidence",
		filters={"assignment": assignment_name},
		fields=[
			"activity_index",
			"activity_type",
			"activity_title",
			"status",
			"score",
			"passed",
			"feedback",
			"criteria",
			"response",
			"modified",
		],
		order_by="activity_index asc",
	)


# Helpers


def _activity(goal_name: str, index: int):
	activities = frappe.get_doc("LMS Goal", goal_name).activities
	index = cint(index)
	if not 0 <= index < len(activities):
		frappe.throw(_("That activity does not exist."), title=_("Invalid Activity"))
	row = activities[index]
	# Every reader gets the partner's name, whichever path wrote the plan.
	return row, characters.name_cast(json.loads(row.content or "{}"))


def _learner_view(index: int, row, evidence) -> dict:
	"""The activity without what would give the answers away."""
	# Older plans and revisions can lack the partner's name; the learner never sees a nameless one.
	content = characters.name_cast(json.loads(row.content or "{}"))
	if row.activity_type == "Scenario":
		content["choices"] = [{"text": c.get("text")} for c in content.get("choices") or []]
	elif row.activity_type == "Check":
		# Each learner gets their own questions from the bank, through start_check.
		content = {}
	elif row.activity_type == "Role-play":
		content = {
			key: content.get(key)
			for key in ("cast", "character", "character_role", "setting", "learner_task", "pass_mark")
		} | {
			"criteria": [c.get("criterion") for c in content.get("rubric") or []],
			"exchanges": roleplay_reply_cap(content),
		}
	return {
		"index": index,
		"activity_type": row.activity_type,
		"title": row.title,
		"summary": row.summary,
		"minutes": row.minutes,
		"content": content,
		"evidence": evidence
		and {
			"status": evidence.status,
			"score": evidence.score,
			"passed": evidence.passed,
			"feedback": evidence.feedback,
			"criteria": json.loads(evidence.criteria or "[]"),
			"response": json.loads(evidence.response or "{}"),
			"flow_session": evidence.flow_session,
		},
		"done": _is_done(row, evidence),
	}


def _tried_everything(assignment) -> bool:
	"""Every part has a result, passed or not: the same rule the finish page shows the form by."""
	activities = frappe.get_doc("LMS Goal", assignment.goal).activities or []
	evidence = _evidence_by_index(assignment.name)
	return bool(activities) and all(_is_done(row, evidence.get(i)) for i, row in enumerate(activities))


def _is_done(row, evidence) -> bool:
	if not evidence:
		return False
	if row.activity_type in ("Role-play", "Lesson"):
		return evidence.status == "Graded"
	return True


def _evidence_by_index(assignment_name: str) -> dict:
	return {
		row.activity_index: row
		for row in frappe.get_all(
			"LMS Goal Evidence",
			filters={"assignment": assignment_name},
			fields=[
				"name",
				"activity_index",
				"status",
				"score",
				"passed",
				"feedback",
				"criteria",
				"response",
				"flow_session",
			],
		)
	}


def _save_evidence(assignment, index: int, activity, **values) -> None:
	name = frappe.db.get_value("LMS Goal Evidence", {"assignment": assignment.name, "activity_index": index})
	doc = frappe.get_doc("LMS Goal Evidence", name) if name else frappe.new_doc("LMS Goal Evidence")
	doc.update(
		{
			"assignment": assignment.name,
			"goal": assignment.goal,
			"member": assignment.member,
			"activity_index": index,
			"activity_type": activity.activity_type,
			"activity_title": activity.title,
			**{k: (json.dumps(v) if k == "response" else v) for k, v in values.items()},
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - evidence is the system's record of the learner's own session
	doc.save(ignore_permissions=True)


def _threshold(goal_name: str) -> float:
	return flt(frappe.db.get_value("LMS Goal", goal_name, "mastery_threshold")) or 80


ROLEPLAY_EXCHANGES = 4

# Evidence for a step the admin removed: kept for the record, but no longer any step's.
REMOVED_STEP = -1


def activity_moves(goal, incoming: list[dict]) -> dict[int, int] | None:
	"""Where each saved step's position goes in the edited plan, matched by row name.

	Learner evidence is filed by position, so removing or reordering a step must move it.
	None when nothing moves.
	"""
	new_index = {row.get("name"): i for i, row in enumerate(incoming) if row.get("name")}
	moves = {old: new_index.get(row.name, REMOVED_STEP) for old, row in enumerate(goal.activities or [])}
	return moves if any(old != new for old, new in moves.items()) else None


def move_evidence(goal: str, moves: dict[int, int]) -> None:
	"""Refile the goal's evidence after its steps moved, then recount everyone's progress."""
	rows = frappe.get_all(
		"LMS Goal Evidence",
		filters={"goal": goal, "activity_index": ("in", list(moves))},
		fields=["name", "activity_index", "assignment"],
	)
	for row in rows:
		frappe.db.set_value(
			"LMS Goal Evidence", row.name, "activity_index", moves[row.activity_index], update_modified=False
		)
	for assignment in {row.assignment for row in rows}:
		refresh_assignment(assignment)


# Added by the server to the learner's last reply, so the character knows to close. The chat
# and the grader never see it. Kept in step with SYSTEM_NOTE in useFlowChat.ts.
SYSTEM_NOTE = "\n\n[SYSTEM NOTE] "
ALL_COVERED_NOTE = (
	"The learner has covered every point. Answer with a short closing line in character, and ask "
	"no new question."
)
LAST_REPLY_NOTE = (
	"That was the learner's last reply. Answer it with a short closing line in character, "
	"and ask no new question."
)


def roleplay_reply(session: str, message: str) -> dict:
	"""Send the learner's reply to a role-play, marking their last one so the character closes."""
	from frappe.flow.api.api import run

	conversation = learner.for_session(session, frappe.session.user, kind="roleplay")
	if not conversation:
		frappe.throw(_("This conversation is not one of your role-plays."), frappe.PermissionError)
	content = conversation.content
	said = [turn["text"] for turn in _transcript(session) if turn["speaker"] == "Learner"]
	replies = sum(1 for text in said if counts_as_reply(text))
	limit = roleplay_reply_cap(content)
	if replies >= limit or len(said) >= 2 * limit:
		frappe.throw(_("That's all your replies. See how you did."), title=_("Conversation Over"))
	last = replies + 1 == limit and counts_as_reply(message)
	message = one_question.with_what_they_saw(session, message)
	if last:
		message = message + SYSTEM_NOTE + LAST_REPLY_NOTE
	elif note := points_note(content, covered_points(session)):
		message = message + SYSTEM_NOTE + note
	return run(session, message)


def points_note(content: dict, covered: list[int]) -> str:
	"""What the character still has to steer the learner to, sent with each of their replies."""
	rubric = content.get("rubric") or []
	open_points = [f"{i}. {row.get('criterion')}" for i, row in enumerate(rubric) if i not in covered]
	if not rubric:
		return ""
	if not open_points:
		return ALL_COVERED_NOTE
	return (
		"Points still to cover: " + "; ".join(open_points) + ". If this reply covers any of them, "
		"call cover_point for each. Then steer your next question to one that is still open."
	)


# Sent by the page, hidden like a moment's result, when a lesson turn left the learner nothing to
# answer. Kept in step with KEEP_GOING in useFlowChat.ts.
KEEP_GOING = "KEEP_GOING"
KEEP_GOING_NOTE = (
	"Your last turn ended without a question or an exercise, so the learner has nothing to answer. "
	"Carry on from where you stopped: ask your next question, or show the next exercise. Do not "
	"repeat what you already said."
)


def lesson_reply(session: str, message: str) -> dict:
	"""Send the learner's reply in a lesson, with what they saw of a reply that was shortened."""
	from frappe.flow.api.api import run

	from lms.lms.ai.tools import free_turn_moment

	if not learner.for_session(session, frappe.session.user):
		frappe.throw(_("This conversation is not one of your lessons."), frappe.PermissionError)
	free_turn_moment(session)
	if message.strip() == KEEP_GOING:
		message = KEEP_GOING + SYSTEM_NOTE + KEEP_GOING_NOTE
	return run(session, one_question.with_what_they_saw(session, message))


def checked_turn(session: str) -> dict:
	"""The latest turn of the learner's lesson or role-play, held to one question, and whether a
	lesson turn stopped with nothing for the learner to answer."""
	if frappe.db.get_value("Flow Session", session, "owner") != frappe.session.user:
		frappe.throw(_("This conversation is not yours."), frappe.PermissionError)
	shown = one_question.check_turn(session)
	return {"shown": shown, "stalled": _stalled(session, shown)}


def _stalled(session: str, shown: dict[str, str]) -> bool:
	"""Whether the latest turn of a lesson still being taught left the learner nothing to answer."""
	conversation = learner.for_session(session, kind="lumi")
	if not conversation or conversation.status == "Graded":
		return False
	rows = frappe.get_all(
		"Flow Session Message",
		filters={"parent": session},
		fields=["role", "content", "tool_calls", "tool_call_id"],
		order_by="idx asc",
	)
	return turn_stalled(rows, shown)


def turn_stalled(rows: list[dict], shown: dict[str, str]) -> bool:
	"""A turn that asked nothing and showed no exercise, from the session's messages in order and
	what the one-question check made of its replies. A turn answering a keep-going nudge counts
	as settled, so the page never loops."""
	from lms.lms.ai.tools import NOT_SHOWN

	last_user = max((i for i, row in enumerate(rows) if row["role"] == "user"), default=-1)
	if last_user < 0 or (rows[last_user]["content"] or "").startswith(KEEP_GOING):
		return False
	turn = rows[last_user + 1 :]
	texts = [(row["content"] or "").strip() for row in turn if row["role"] == "assistant"]
	if any("?" in shown.get(text, text) for text in texts if text):
		return False
	calls = {
		call.get("id"): call.get("name") or call.get("function", {}).get("name") or ""
		for row in turn
		if row["role"] == "assistant"
		for call in json.loads(row.get("tool_calls") or "[]")
	}
	return not any(
		row["role"] == "tool"
		and "show_moment" in calls.get(row.get("tool_call_id"), "")
		and not (row["content"] or "").startswith(NOT_SHOWN)
		for row in turn
	)


def transcription_hint(session: str, user: str) -> str:
	"""Words Whisper should expect in this conversation: the skill, its key ideas, the cast."""
	return ". ".join(_conversation_words(session, user))[:600]


def spoken_names(session: str, user: str) -> list[str]:
	"""The names of this conversation, so the page can put a misheard one right: the ones its
	material uses and the cast's. Headings are left out: their first words are not names."""
	names = _conversation_words(session, user, names_only=True)
	return [name for name in names if re.fullmatch(r"[A-Z][\w-]+", name)][:40]


def _conversation_words(session: str, user: str, names_only: bool = False) -> list[str]:
	conversation = learner.for_session(session, user)
	if not conversation:
		return []
	key_ideas = conversation.key_ideas
	# The names the material uses come first: without them Whisper hears "Frappe" as "Flappy".
	words = proper_names([f"{idea['heading']}. {idea['body'] or ''}" for idea in key_ideas])
	if not names_only:
		words += [owner.get_value(conversation.owner, "title")]
		words += [idea["heading"] for idea in key_ideas]
	content = conversation.content
	words += [content.get("character")] if names_only else [content.get("character"), content.get("setting")]
	words += [member.get("name") for member in characters.CAST.values()]
	return list(dict.fromkeys(word.strip().rstrip(".") for word in words if word))


def proper_names(texts: list[str], limit: int = 15) -> list[str]:
	"""The names a text uses most: capitalised words that do not just start a sentence, and
	acronyms, such as the organisation, its documents and its teams."""
	counts: dict[str, int] = {}
	for text in texts:
		for sentence in re.split(r"(?<=[.!?:])\s+", text or ""):
			for word in re.findall(r"\b[A-Z][\w-]*[A-Za-z0-9]", sentence)[1:]:
				counts[word] = counts.get(word, 0) + 1
			first = re.match(r"\s*([A-Z]{2,}[\w-]*)", sentence)
			if first:
				counts[first.group(1)] = counts.get(first.group(1), 0) + 1
	return sorted(counts, key=lambda word: -counts[word])[:limit]


# A greeting or "can you repeat that?" is not an answer, so it does not use up a reply.
REPEAT_REQUEST = re.compile(r"\b(repeat|say (that|it) again|pardon|didn'?t (catch|hear)|come again)\b", re.I)
SHORTEST_REPLY = 6


def counts_as_reply(text: str) -> bool:
	"""Whether a learner's turn counts towards their replies. The page counts the same way."""
	return len((text or "").split()) >= SHORTEST_REPLY and not REPEAT_REQUEST.search(text or "")


def roleplay_exchanges(content: dict) -> int:
	"""How many replies the role-play is written for."""
	return min(max(int(content.get("exchanges") or ROLEPLAY_EXCHANGES), 2), 8)


def roleplay_reply_cap(content: dict) -> int:
	"""The most replies a learner gets. With points to cover, the conversation goes on until
	they are all covered, up to twice the replies it is written for, so it always ends."""
	exchanges = roleplay_exchanges(content)
	return min(exchanges * 2, 12) if content.get("rubric") else exchanges


def _roleplay_brief(content: dict, learner_situations: list[str] | None = None) -> str:
	# Setting and task are written to the learner ("you are the member of staff"), so they go
	# under the learner's name: a character handed them as its own plays the learner instead.
	return "BRIEF\n" + json.dumps(
		{
			"the_learners_own_situations": learner_situations or [],
			"you_play": content.get("character"),
			"your_role": content.get("character_role"),
			"personality": " ".join(
				part
				for part in (
					characters.CAST.get(content.get("cast"), {}).get("personality"),
					content.get("personality"),
				)
				if part
			),
			"scene_as_told_to_the_learner": content.get("setting"),
			"what_the_learner_must_do": content.get("learner_task"),
			"your_opening_line": content.get("opening_line"),
			"learner_replies": roleplay_exchanges(content),
			"most_replies": roleplay_reply_cap(content),
			"what_counts": [
				{"point": i, "criterion": row.get("criterion"), "good": row.get("good")}
				for i, row in enumerate(content.get("rubric") or [])
			],
		}
	)


# The points of a role-play the learner has covered, as the character judged them while talking.
POINTS_TTL = 7 * 24 * 60 * 60


def _points_key(session: str) -> str:
	return f"lms:roleplay-points:{session}"


def covered_points(session: str) -> list[int]:
	return sorted(frappe.cache.get_value(_points_key(session)) or [])


def cover_point(session: str, user: str, point: int) -> list[int]:
	"""Record one covered point and tell the learner's page."""
	covered = sorted({*covered_points(session), int(point)})
	frappe.cache.set_value(_points_key(session), covered, expires_in_sec=POINTS_TTL)
	frappe.publish_realtime(
		"lms_roleplay_points", {"session": session, "points": covered}, user=user, after_commit=False
	)
	return covered


def roleplay_points(session: str) -> list[int]:
	"""The points of the learner's role-play covered so far."""
	if frappe.db.get_value("Flow Session", session, "owner") != frappe.session.user:
		frappe.throw(_("This conversation is not yours."), frappe.PermissionError)
	return covered_points(session)


def _transcript(session_name: str) -> list[dict]:
	"""The learner and character turns, without the brief that opened the session."""
	from frappe.flow.lib.session import sync_with_retry

	sync_with_retry(frappe.get_doc("Flow Session", session_name))
	messages = frappe.get_all(
		"Flow Session Message",
		filters={"parent": session_name, "role": ("in", ("user", "assistant"))},
		fields=["role", "content"],
		order_by="idx asc",
	)
	turns = [
		{
			"speaker": "Learner" if m.role == "user" else "Character",
			"text": m.content.split(SYSTEM_NOTE)[0],
		}
		for m in messages
		if m.content
	]
	return turns[1:] if turns and turns[0]["text"].startswith("BRIEF") else turns
