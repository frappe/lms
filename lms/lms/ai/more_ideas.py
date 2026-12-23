"""Suggesting more key ideas for a lesson with Lumi, from the course's material, for its author to
edit in the lesson's Change dialog. Nothing is saved until the author saves the lesson."""

import frappe
from frappe import _
from frappe.utils import cstr

<<<<<<< HEAD
from lms.lms.ai import learner, material, outcome, owner, setup
=======
from lms.lms.ai import course_builder, learner, material, outcome, owner, setup
from lms.lms.ai.tools import MAX_KEY_IDEAS
>>>>>>> 141695b (refactor(ai): one Course Builder agent with a skill per step)

SUGGESTED = "lms_more_key_ideas:{session}"


def suggest(lesson: str, points: list[dict]) -> str:
	"""Ask the key idea writer for ideas the lesson does not have yet. `points` are the key ideas as
	the dialog holds them, saved or not. Returns the Flow Session it works in."""
	from lms.lms.ai.course_plan import material_for
	from lms.lms.ai.tools import MAX_KEY_IDEAS

	if learner.lesson_kind(lesson) != "lumi":
		frappe.throw(_("Only a lesson with Lumi has key ideas."), title=_("Not a Lesson with Lumi"))
	course = frappe.get_doc("LMS Course", frappe.db.get_value("Course Lesson", lesson, "course"))
	points = [
		{"heading": cstr(point.get("heading")).strip(), "body": cstr(point.get("body")).strip()}
		for point in points
		if cstr(point.get("heading")).strip()
	]
	room = MAX_KEY_IDEAS - len(points)
	if room <= 0:
		frappe.throw(
			_("A lesson holds at most {0} key ideas.").format(MAX_KEY_IDEAS), title=_("Lesson Is Full")
		)
	if material.is_reading(course.name):
		frappe.throw(_("Still reading your material. Try again once it's done."), title=_("Still Reading"))
	if not material.course_sources(course.name):
		frappe.throw(_("Add your material first, so the ideas come from it."), title=_("No Material Yet"))
	with owner.as_system():
		setup.ensure_agents()
	session = course_builder.open_session(_("Key ideas for {0}").format(course.title))
	course_builder.send(
		session,
		course_builder.ADD_KEY_IDEAS,
		"\n".join(
			[
				f"Goal: {course.name}",
				f"Title: {course.title}",
				f"The admin's request, in their words: {(course.ai_goal or '').strip() or 'Not given'}",
				f"At most: {room}",
				"",
				"Key ideas the lesson already has:",
				*[f"- {point['heading']}: {point['body']}" for point in points],
				"",
				"Material:",
				material_for(course),
			]
		),
	)
	return session.name


def offer(course: str, session: str, ideas: list[dict]) -> None:
	"""Keep the ideas for the author's dialog to pick up; the lesson itself is not changed."""
	# tools loads Flow, which Frappe 16 has only from 16.60.0.
	from lms.lms.ai.tools import MAX_KEY_IDEAS

	ideas = [
		{
			"heading": idea["heading"].strip(),
			"body": (idea.get("body") or "").strip(),
			"source": (idea.get("source") or "").strip(),
		}
		for idea in ideas
		if (idea.get("heading") or "").strip()
	][:MAX_KEY_IDEAS]
	frappe.cache.set_value(
		SUGGESTED.format(session=session), {"course": course, "ideas": ideas}, expires_in_sec=60 * 60
	)


def state(session: str) -> dict:
	"""Whether the ideas are still being written, and the ideas or a plain error once it ends."""
	suggestion = frappe.cache.get_value(SUGGESTED.format(session=session))
	if suggestion:
		return {"running": False, "ideas": suggestion["ideas"], "error": None}
	return {"ideas": [], **outcome.unfinished(session, _("No key ideas came through. Try again."))}
