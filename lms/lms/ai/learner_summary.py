"""How learners are doing in an AI course, for its staff."""

import datetime
import json
from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from lms.lms.ai import ideas, learner
from lms.lms.ai.course_learning import (
	DEFAULT_PASS_MARK,
	EVIDENCE,
	PASSING_RULES,
	SCORED_KINDS,
	refresh_enrollment,
	scored_members,
)

if TYPE_CHECKING:
	from lms.lms.ai.learner import Outline
	from lms.lms.doctype.lms_enrollment.lms_enrollment import LMSEnrollment
	from lms.lms.doctype.lms_lesson_evidence.lms_lesson_evidence import LMSLessonEvidence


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


def learner_summary(enrollment_name: str) -> dict:
	"""What the Finish lesson and the progress dialog show: each lesson's result, the score, what to
	work on, and which of the course's rules are met."""
	enrollment = frappe.get_doc("LMS Enrollment", enrollment_name)
	state = refresh_enrollment(enrollment.name)
	course = frappe.get_cached_value(
		"LMS Course", enrollment.course, ["name", "title", *PASSING_RULES], as_dict=True
	)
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


def _lesson_result(
	enrollment: "LMSEnrollment", outline: "Outline", lesson: frappe._dict, evidence: frappe._dict | None
) -> dict | None:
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


def _last_active(enrollment: "LMSEnrollment") -> datetime.datetime | None:
	def newest(doctype: str, filters: dict) -> datetime.datetime | None:
		rows = frappe.get_all(doctype, filters=filters, pluck="modified", order_by="modified desc", limit=1)
		return rows[0] if rows else None

	mine = {"course": enrollment.course, "member": enrollment.member}
	times = [
		newest(EVIDENCE, {"enrollment": enrollment.name}),
		newest("LMS Course Progress", mine),
		newest("LMS Quiz Submission", mine),
	]
	return max((t for t in times if t), default=None)


def _work_on(enrollment: "LMSEnrollment") -> str | None:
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
