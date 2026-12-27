"""A member's results on the quizzes, assignments and exercises of some lessons."""

import datetime

import frappe
from frappe.query_builder import Case, Order
from frappe.utils import cint, flt
from pypika import functions as fn

from lms.lms.access.submission import open_to_caller

ASSESSMENT_KINDS = {
	"LMS Quiz": "quiz",
	"LMS Assignment": "assignment",
	"LMS Programming Exercise": "exercise",
}


# What each stored result is called on the dashboards.
RESULT_STATUSES = {
	"Pass": "passed",
	"Fail": "failed",
	"Not Graded": "to_review",
	"Passed": "passed",
	"Failed": "failed",
}


def lesson_assessment_results(lessons: list[str], member: str) -> dict:
	"""The member's result on each quiz, assignment and programming exercise the lessons hold,
	by lesson."""
	if not lessons:
		return {}
	LessonAssessment = frappe.qb.DocType("LMS Lesson Assessment")
	links = (
		frappe.qb.from_(LessonAssessment)
		.select(LessonAssessment.parent, LessonAssessment.assessment_type, LessonAssessment.assessment_name)
		.where(
			LessonAssessment.parent.isin(lessons)
			& LessonAssessment.assessment_type.isin(list(ASSESSMENT_KINDS))
			& (fn.Coalesce(LessonAssessment.instructor_only, 0) == 0)
		)
		.orderby(LessonAssessment.idx)
		.run(as_dict=True)
	)
	names = {doctype: [] for doctype in ASSESSMENT_KINDS}
	for link in links:
		names[link.assessment_type].append(link.assessment_name)
	results = member_results(*names.values(), member)
	by_lesson = {}
	for link in links:
		if result := results.get((ASSESSMENT_KINDS[link.assessment_type], link.assessment_name)):
			by_lesson.setdefault(link.parent, []).append(result)
	return by_lesson


def member_results(
	quiz_names: list[str], assignment_names: list[str], exercise_names: list[str], member: str
) -> dict[tuple[str, str], dict]:
	"""The member's best quiz score and latest assignment and exercise, by kind and name."""
	return {
		**quiz_results(quiz_names, member),
		**assignment_results(assignment_names, member),
		**exercise_results(exercise_names, member),
	}


def quiz_results(names: list[str], member: str) -> dict[tuple[str, str], dict]:
	Quiz = frappe.qb.DocType("LMS Quiz")
	QuizSubmission = frappe.qb.DocType("LMS Quiz Submission")
	rows = (
		frappe.qb.from_(Quiz)
		.left_join(QuizSubmission)
		.on(
			(QuizSubmission.quiz == Quiz.name) & open_to_caller(QuizSubmission, "LMS Quiz Submission", member)
		)
		.select(
			Quiz.name,
			Quiz.title,
			fn.Max(QuizSubmission.percentage).as_("score"),
			fn.Max(
				Case()
				.when(
					fn.Coalesce(QuizSubmission.percentage, 0)
					>= fn.Coalesce(QuizSubmission.passing_percentage, 0),
					1,
				)
				.else_(0)
			).as_("passed"),
			fn.Count(QuizSubmission.name).as_("attempts"),
			fn.Max(QuizSubmission.creation).as_("at"),
		)
		.where(Quiz.name.isin(names or [""]))
		.groupby(Quiz.name, Quiz.title)
		.run(as_dict=True)
	)
	results = {}
	for quiz in rows:
		attempts = cint(quiz.attempts)
		status = ("passed" if quiz.passed else "failed") if attempts else "not_attempted"
		results["quiz", quiz.name] = {
			**_result("quiz", quiz.name, quiz.title, status, attempts, quiz.at),
			"score": flt(quiz.score, 1) if attempts else None,
		}
	return results


def assignment_results(names: list[str], member: str) -> dict[tuple[str, str], dict]:
	Assignment = frappe.qb.DocType("LMS Assignment")
	AssignmentSubmission = frappe.qb.DocType("LMS Assignment Submission")
	rows = (
		frappe.qb.from_(Assignment)
		.left_join(AssignmentSubmission)
		.on(
			(AssignmentSubmission.assignment == Assignment.name)
			& open_to_caller(AssignmentSubmission, "LMS Assignment Submission", member)
		)
		.select(
			Assignment.name,
			Assignment.title,
			AssignmentSubmission.status,
			AssignmentSubmission.creation.as_("at"),
		)
		.where(Assignment.name.isin(names or [""]))
		.orderby(AssignmentSubmission.creation, order=Order.desc)
		.run(as_dict=True)
	)
	latest = {}
	for row in rows:
		latest.setdefault(row.name, row)
	return {
		("assignment", row.name): _result(
			"assignment",
			row.name,
			row.title,
			RESULT_STATUSES.get(row.status, "not_attempted") if row.at else "not_attempted",
			1 if row.at else 0,
			row.at,
		)
		for row in latest.values()
	}


def latest_exercise_submissions(exercises: list[str], member: str) -> dict[str, frappe._dict]:
	"""The member's latest submission of each programming exercise, by exercise."""
	Submission = frappe.qb.DocType("LMS Programming Exercise Submission")
	rows = (
		frappe.qb.from_(Submission)
		.select(Submission.exercise, Submission.status, Submission.creation)
		.where(
			Submission.exercise.isin(exercises or [""])
			& open_to_caller(Submission, "LMS Programming Exercise Submission", member)
		)
		.orderby(Submission.creation, order=Order.desc)
		.run(as_dict=True)
	)
	latest = {}
	for row in rows:
		latest.setdefault(row.exercise, row)
	return latest


def exercise_results(names: list[str], member: str) -> dict[tuple[str, str], dict]:
	titles = dict(
		frappe.get_all(
			"LMS Programming Exercise",
			filters={"name": ["in", names or [""]]},
			fields=["name", "title"],
			as_list=True,
		)
	)
	submissions = latest_exercise_submissions(names, member)
	results = {}
	for name, title in titles.items():
		row = submissions.get(name)
		status = RESULT_STATUSES.get(row.status, "not_attempted") if row else "not_attempted"
		results["exercise", name] = _result(
			"exercise", name, title, status, 1 if row else 0, row.creation if row else None
		)
	return results


def _result(
	kind: str, name: str, title: str | None, status: str, attempts: int, at: datetime.datetime | None
) -> dict:
	return {
		"type": kind,
		"name": name,
		"title": title or name,
		"status": status,
		"score": None,
		"attempts": attempts,
		"at": at,
	}


def course_lessons(courses: list[str]) -> list[frappe._dict]:
	"""Every lesson of the courses with its chapter, in course order."""
	ChapterReference = frappe.qb.DocType("Chapter Reference")
	Chapter = frappe.qb.DocType("Course Chapter")
	LessonReference = frappe.qb.DocType("Lesson Reference")
	Lesson = frappe.qb.DocType("Course Lesson")
	return (
		frappe.qb.from_(ChapterReference)
		.join(Chapter)
		.on(Chapter.name == ChapterReference.chapter)
		.join(LessonReference)
		.on(LessonReference.parent == ChapterReference.chapter)
		.left_join(Lesson)
		.on(Lesson.name == LessonReference.lesson)
		.select(
			ChapterReference.parent.as_("course"),
			ChapterReference.chapter,
			Chapter.title.as_("chapter_title"),
			LessonReference.lesson,
			Lesson.title.as_("lesson_title"),
		)
		.where(ChapterReference.parent.isin(courses or [""]) & (ChapterReference.parenttype == "LMS Course"))
		.orderby(ChapterReference.parent, ChapterReference.idx, LessonReference.idx)
		.run(as_dict=True)
	)


def get_quiz_attempts(quizzes: list[dict], member: str) -> list[dict]:
	"""Every attempt the member made at the quizzes, oldest first, each numbered within its quiz
	and carrying how many attempts the quiz had in all."""
	titles = {quiz["name"]: quiz["title"] for quiz in quizzes}
	QuizSubmission = frappe.qb.DocType("LMS Quiz Submission")
	rows = (
		frappe.qb.from_(QuizSubmission)
		.select(
			QuizSubmission.quiz,
			QuizSubmission.percentage,
			QuizSubmission.passing_percentage,
			QuizSubmission.creation,
		)
		.where(
			QuizSubmission.quiz.isin(list(titles) or [""])
			& open_to_caller(QuizSubmission, "LMS Quiz Submission", member)
		)
		.orderby(QuizSubmission.creation)
		.run(as_dict=True)
	)
	totals = {}
	for row in rows:
		totals[row.quiz] = totals.get(row.quiz, 0) + 1
	numbers = {}
	attempts = []
	for row in rows:
		numbers[row.quiz] = numbers.get(row.quiz, 0) + 1
		passed = flt(row.percentage) >= flt(row.passing_percentage)
		attempts.append(
			{
				"kind": "quiz_passed" if passed else "quiz_failed",
				"title": titles[row.quiz],
				"score": flt(row.percentage, 1),
				"attempt": numbers[row.quiz],
				"attempts": totals[row.quiz],
				"at": row.creation,
			}
		)
	return attempts
