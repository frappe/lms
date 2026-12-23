"""Writing a check's questions again. A course that learners have started can't have its plan
rebuilt, so this is how its check gets better questions: the quiz stays, with its attempts and
scores, and only its question bank changes."""

import frappe
from frappe import _
from frappe.utils import cint

<<<<<<< HEAD
from lms.lms.ai import course_plan, learner, material, owner, quiz_pick, setup
=======
from lms.lms.ai import course_builder, course_plan, learner, material, owner, quiz_pick, setup
from lms.lms.ai.tools import question_bank_size
>>>>>>> 141695b (refactor(ai): one Course Builder agent with a skill per step)

REWRITTEN = "lms_check_rewritten:{session}"
MIN_OPTIONS = 3


def rewrite(lesson: str) -> str:
	"""Ask the question writer for a new bank. Returns the Flow Session it works in."""
<<<<<<< HEAD
	# tools loads Flow, which Frappe 16 has only from 16.60.0.
	from frappe.flow.lib.session import new_session

	from lms.lms.ai.tools import question_bank_size

=======
>>>>>>> 141695b (refactor(ai): one Course Builder agent with a skill per step)
	course, quiz = drafted_check(lesson)
	if material.is_reading(course.name):
		frappe.throw(_("Still reading your material. Try again once it's done."), title=_("Still Reading"))
	ideas = learner.Outline(course.name).first_key_ideas()
	if not ideas:
		frappe.throw(
			_("This course has no lesson with Lumi to write questions from."), title=_("No Key Ideas")
		)
	with owner.as_system():
		setup.ensure_agents()
	session = course_builder.open_session(_("Questions for {0}").format(course.title))
	course_builder.send(
		session,
		course_builder.WRITE_QUESTIONS,
		"\n".join(
			[
				f"Goal: {course.name}",
				f"Check: {lesson}",
				f"Title: {course.title}",
				f"Questions to write: {max(frappe.db.count('LMS Quiz Question', {'parent': quiz}), question_bank_size(len(ideas)))}",
				"",
				"Key ideas:",
				*[f"{idea['idea']}. {idea['heading']}: {idea['body']}" for idea in ideas],
				"",
				*course_plan.material_lines(course_plan.material_for(course)),
			]
		),
	)
	return session.name


def replace(lesson: str, session: str, questions: list[dict]) -> int:
	"""Swap the check's bank for the new questions. Returns how many it now holds."""
	# tools loads Flow, which Frappe 16 has only from 16.60.0.
	from lms.lms.ai.tools import question_bank_size

	course, quiz = drafted_check(lesson)
	ideas = len(learner.Outline(course.name).first_key_ideas())
	complete = [question for question in questions if _complete(question, ideas)]
	if len(complete) < question_bank_size(ideas):
		frappe.throw(
			_(
				"{0} complete questions; write at least {1}. Each needs its key idea, at least 3 options, the index of the right one and an explanation. Save again with all of them."
			).format(len(complete), question_bank_size(ideas)),
			title=_("Incomplete Questions"),
		)
	if telling := [question["question"] for question in complete if _stands_out(question)]:
		frappe.throw(
			_(
				"The right option is much longer than the others in these questions, which gives the answer away: {0}. Make every option about the same length, then save all the questions again."
			).format("; ".join(telling)),
			title=_("Answers Stand Out"),
		)
	if same := [question["question"] for question in complete if _answer_twice(question)]:
		frappe.throw(
			_(
				"A wrong option is the right answer in other units in these questions, so a learner who picks it is right: {0}. Use a wrong amount that is really different, then save all the questions again."
			).format("; ".join(same)),
			title=_("Answer Given Twice"),
		)
	doc = frappe.get_doc("LMS Quiz", quiz)
	old = [row.question for row in doc.questions]
	doc.set("questions", [{"question": course_plan._make_question(q), "marks": 1} for q in complete])
	# The course keeps how many each learner gets, as it does for a rebuilt plan. A limit must be
	# below the bank's size; at or above it everyone gets every question.
	limit = cint(course.check_questions) or cint(doc.limit_questions_to)
	doc.limit_questions_to = limit if 0 < limit < len(complete) else 0
	# nosemgrep: lms-unjustified-ignore-permissions - the quiz was drafted for this course, whose builder asked
	doc.save(ignore_permissions=True)
	for question in old:
		_drop(question)
	quiz_pick.forget(quiz)
	frappe.cache.set_value(REWRITTEN.format(session=session), len(complete), expires_in_sec=60 * 60)
	return len(complete)


def state(session: str) -> dict:
	"""Whether the questions are still being written, and a plain error if none came through."""
	from frappe.flow.lib.session import sync_with_retry

	if frappe.cache.get_value(REWRITTEN.format(session=session)):
		return {"running": False, "error": None}
	sync_with_retry(frappe.get_doc("Flow Session", session))
	if frappe.cache.get_value(REWRITTEN.format(session=session)):
		return {"running": False, "error": None}
	run = frappe.db.get_value(
		"Flow Run", {"session": session}, ["status", "error"], as_dict=True, order_by="creation desc"
	)
	if not run or run.status not in ("Completed", "Failed", "Denied"):
		return {"running": True, "error": None}
	return {
		"running": False,
		"error": setup.friendly_error(run.error) or _("No questions came through. Try again."),
	}


def drafted_check(lesson: str):
	"""The lesson's course and its quiz, when the plan drafted that quiz for this course."""
	course = frappe.get_doc("LMS Course", frappe.db.get_value("Course Lesson", lesson, "course"))
	course_plan.require_built_with_ai(course)
	quiz = learner.Outline(course.name).quiz(lesson)
	if not quiz or frappe.db.get_value("LMS Quiz", quiz, "drafted_for_course") != course.name:
		frappe.throw(
			_("Only a check the plan wrote can have its questions rewritten."), title=_("Not a Drafted Check")
		)
	return course, quiz


def _complete(question: dict, ideas: int) -> bool:
	options = [option for option in question.get("options") or [] if (option or "").strip()]
	return bool(
		(question.get("question") or "").strip()
		and (question.get("explanation") or "").strip()
		and len(options) >= MIN_OPTIONS
		and len(options) == len(question["options"])
		and 0 <= cint(question.get("answer_index")) < len(options)
		and 0 <= cint(question.get("idea")) < ideas
	)


def _stands_out(question: dict) -> bool:
	from lms.lms.ai.tools import length_gives_away

	options = list(question["options"])
	return length_gives_away(options.pop(cint(question["answer_index"])), options)


def _answer_twice(question: dict) -> bool:
	"""Whether a wrong option is the right one in other units, such as 90 days for three months."""
	from lms.lms.ai.tools import says_the_same

	options = list(question["options"])
	right = options.pop(cint(question["answer_index"]))
	return any(says_the_same(wrong, right) for wrong in options)


def _drop(question: str) -> None:
	"""Delete a question nothing points at. One a learner answered stays, so their attempt still reads."""
	used = frappe.db.exists("LMS Quiz Question", {"question": question}) or frappe.db.exists(
		"LMS Quiz Result", {"question_name": question}
	)
	if not used:
		# nosemgrep: lms-unjustified-ignore-permissions - the question belonged only to this drafted check
		frappe.delete_doc("LMS Question", question, ignore_permissions=True, force=True)
