"""One student's page in the batch dashboard."""

import frappe
from frappe import _
from frappe.query_builder import Case, Order
from frappe.utils import cint, flt, get_datetime
from pypika import functions as fn

from lms.lms.dashboard.batch_members import (
	_batch_dashboard_context,
	_batch_student_row,
	_batch_students_query,
	_course_progress_by_member,
	_isin,
)
from lms.lms.dashboard.common import _lesson_assessment_results, _quiz_attempts


@frappe.whitelist(methods=["GET"])
def get_batch_student_detail(batch: str, enrollment: str) -> dict:
	"""One student's progress in the batch: courses by chapter, classes, assessments, evaluation,
	recent activity and feedback."""
	context = _batch_dashboard_context(batch)
	if not isinstance(enrollment, str) or not enrollment:
		frappe.throw(_("Pass the enrollment name as text."), title=_("Invalid enrollment"))
	query, fields, Enrollment = _batch_students_query(context, None, None)
	row = query.select(*fields).where(Enrollment.name == enrollment).run(as_dict=True)
	if not row:
		frappe.throw(_("This student is not enrolled in this batch."), frappe.DoesNotExistError)
	row = row[0]
	member = row.member
	student = _batch_student_row(row, context, _course_progress_by_member(context, [member]))
	lessons = _batch_course_lessons(context)
	courses = _student_course_outline(context, member, lessons)
	classes = _student_classes(context, member)
	assessments = _student_assessments(context, member)
	course_assessments = _student_course_assessments(context, lessons, member)
	quiz_attempts = _quiz_attempts(
		[row for row in (*assessments, *course_assessments) if row["type"] == "quiz"], member
	)
	evaluation = _student_evaluation(context.name, member)
	feedback = frappe.db.get_value(
		"LMS Batch Feedback",
		{"batch": context.name, "member": member},
		["content", "instructors", "value", "feedback"],
		as_dict=True,
	)
	return {
		**student,
		"courses": courses,
		"classes": classes,
		"assessments": assessments,
		"course_assessments": course_assessments,
		"evaluation_detail": evaluation,
		"activity": _student_activity(
			student, courses, classes, [*assessments, *course_assessments], quiz_attempts, evaluation
		),
		"feedback": {
			"rating": _average_stars(feedback.content, feedback.instructors, feedback.value),
			"text": feedback.feedback,
		}
		if feedback
		else None,
	}


def _average_stars(*ratings) -> float | None:
	"""Mean of the given 0-1 ratings in stars; a blank (0) rating is left out, as in feedback summaries."""
	rated = [flt(rating) for rating in ratings if flt(rating)]
	return flt(sum(rated) / len(rated) * 5, 1) if rated else None


def _batch_course_lessons(context: frappe._dict) -> list[frappe._dict]:
	"""Every lesson of the batch's courses with its chapter, in course order."""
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
		.where(
			_isin(ChapterReference.parent, context.course_names)
			& (ChapterReference.parenttype == "LMS Course")
		)
		.orderby(ChapterReference.parent, ChapterReference.idx, LessonReference.idx)
		.run(as_dict=True)
	)


def _student_course_outline(context: frappe._dict, member: str, lessons: list[frappe._dict]) -> list[dict]:
	"""Each batch course's chapters with the lessons the member has completed, and the lesson up next."""
	Progress = frappe.qb.DocType("LMS Course Progress")
	Enrollment = frappe.qb.DocType("LMS Enrollment")
	completed = (
		frappe.qb.from_(Progress)
		.select(Progress.course, Progress.lesson, fn.Max(Progress.modified).as_("at"))
		.where(
			(Progress.member == member)
			& (Progress.status == "Complete")
			& _isin(Progress.course, context.course_names)
		)
		.groupby(Progress.course, Progress.lesson)
		.run(as_dict=True)
	)
	done = {(row.course, row.lesson): row.at for row in completed}
	progress = dict(
		frappe.qb.from_(Enrollment)
		.select(Enrollment.course, fn.Max(Enrollment.progress))
		.where((Enrollment.member == member) & _isin(Enrollment.course, context.course_names))
		.groupby(Enrollment.course)
		.run()
	)

	outline = []
	for course in context.courses:
		chapters, up_next = {}, None
		for lesson in (row for row in lessons if row.course == course.course):
			chapter = chapters.setdefault(
				lesson.chapter, {"title": lesson.chapter_title, "lessons": 0, "completed": 0}
			)
			chapter["lessons"] += 1
			if (course.course, lesson.lesson) in done:
				chapter["completed"] += 1
			elif up_next is None:
				up_next = {
					"chapter": lesson.chapter_title,
					"lesson": lesson.lesson_title,
					"number": chapter["lessons"],
					"of": None,
					"chapter_key": lesson.chapter,
				}
		if up_next:
			up_next["of"] = chapters[up_next.pop("chapter_key")]["lessons"]
		finished_at = [at for (c, _lesson), at in done.items() if c == course.course]
		total = sum(chapter["lessons"] for chapter in chapters.values())
		completed_count = sum(chapter["completed"] for chapter in chapters.values())
		outline.append(
			{
				"course": course.course,
				"title": course.title or course.course,
				"progress": flt(progress.get(course.course)),
				"lessons": total,
				"completed": completed_count,
				"up_next": up_next if completed_count else None,
				"finished_at": max(finished_at) if total and completed_count >= total else None,
				"chapters": list(chapters.values()),
			}
		)
	return outline


def _student_classes(context: frappe._dict, member: str) -> list[dict]:
	"""Every batch class, oldest first, as attended, missed or upcoming for the member."""
	Participant = frappe.qb.DocType("LMS Live Class Participant")
	joined = {
		row.live_class: row
		for row in frappe.qb.from_(Participant)
		.select(
			Participant.live_class,
			fn.Sum(fn.Coalesce(Participant.duration, 0)).as_("minutes"),
			fn.Min(Participant.joined_at).as_("joined_at"),
		)
		.where(
			(Participant.member == member)
			& _isin(Participant.live_class, [row.name for row in context.classes])
		)
		.groupby(Participant.live_class)
		.run(as_dict=True)
	}
	classes = []
	for row in context.classes:
		held = row.name in context.held
		attended = joined.get(row.name)
		status = "upcoming" if not held else "attended" if attended else "missed"
		classes.append(
			{
				"name": row.name,
				"title": row.title,
				"date": row.date,
				"time": row.time,
				"status": status,
				"minutes": cint(attended.minutes) if attended else None,
				"joined_at": attended.joined_at if attended else None,
			}
		)
	return classes


def _student_assessments(context: frappe._dict, member: str) -> list[dict]:
	"""The member's best result on each of the batch's quizzes, assignments and exercises."""
	Quiz = frappe.qb.DocType("LMS Quiz")
	QuizSubmission = frappe.qb.DocType("LMS Quiz Submission")
	Assignment = frappe.qb.DocType("LMS Assignment")
	AssignmentSubmission = frappe.qb.DocType("LMS Assignment Submission")
	Exercise = frappe.qb.DocType("LMS Programming Exercise")
	ExerciseSubmission = frappe.qb.DocType("LMS Programming Exercise Submission")
	quizzes = (
		frappe.qb.from_(Quiz)
		.left_join(QuizSubmission)
		.on((QuizSubmission.quiz == Quiz.name) & (QuizSubmission.member == member))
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
		.where(_isin(Quiz.name, context.quizzes))
		.groupby(Quiz.name, Quiz.title)
		.run(as_dict=True)
	)
	assignments = (
		frappe.qb.from_(Assignment)
		.left_join(AssignmentSubmission)
		.on((AssignmentSubmission.assignment == Assignment.name) & (AssignmentSubmission.member == member))
		.select(
			Assignment.name,
			Assignment.title,
			AssignmentSubmission.status,
			AssignmentSubmission.creation.as_("at"),
		)
		.where(_isin(Assignment.name, context.assignments))
		.orderby(AssignmentSubmission.creation, order=Order.desc)
		.run(as_dict=True)
	)
	exercises = (
		frappe.qb.from_(Exercise)
		.left_join(ExerciseSubmission)
		.on((ExerciseSubmission.exercise == Exercise.name) & (ExerciseSubmission.member == member))
		.select(
			Exercise.name, Exercise.title, ExerciseSubmission.status, ExerciseSubmission.creation.as_("at")
		)
		.where(_isin(Exercise.name, context.exercises))
		.orderby(ExerciseSubmission.creation, order=Order.desc)
		.run(as_dict=True)
	)

	rows = []
	for quiz in quizzes:
		attempted = cint(quiz.attempts) > 0
		rows.append(
			{
				"type": "quiz",
				"name": quiz.name,
				"title": quiz.title or quiz.name,
				"status": ("passed" if quiz.passed else "failed") if attempted else "not_attempted",
				"score": flt(quiz.score, 1) if attempted else None,
				"at": quiz.at,
			}
		)
	statuses = {
		"Pass": "passed",
		"Fail": "failed",
		"Not Graded": "to_review",
		"Passed": "passed",
		"Failed": "failed",
	}
	for kind, items in (("assignment", assignments), ("exercise", exercises)):
		seen = set()
		for item in items:
			if item.name in seen:
				continue
			seen.add(item.name)
			rows.append(
				{
					"type": kind,
					"name": item.name,
					"title": item.title or item.name,
					"status": statuses.get(item.status, "not_attempted") if item.at else "not_attempted",
					"score": None,
					"at": item.at,
				}
			)
	return rows


def _student_course_assessments(
	context: frappe._dict, lessons: list[frappe._dict], member: str
) -> list[dict]:
	"""The member's result on each quiz, assignment and exercise in the batch's course lessons, once
	each and in course order, leaving out those the batch assesses itself."""
	results = _lesson_assessment_results([lesson.lesson for lesson in lessons], member)
	seen = {("quiz", name) for name in context.quizzes}
	seen.update(("assignment", name) for name in context.assignments)
	seen.update(("exercise", name) for name in context.exercises)
	rows = []
	for course in context.courses:
		for lesson in lessons:
			if lesson.course != course.course:
				continue
			for result in results.get(lesson.lesson, []):
				key = (result["type"], result["name"])
				if key in seen:
					continue
				seen.add(key)
				rows.append(
					{**result, "course": course.course, "course_title": course.title or course.course}
				)
	return rows


def _student_evaluation(batch: str, member: str) -> dict:
	"""The member's latest evaluation request, evaluation and certificate in the batch."""
	request = frappe.db.get_value(
		"LMS Certificate Request",
		{"batch_name": batch, "member": member, "status": ["!=", "Cancelled"]},
		["date", "start_time", "status", "evaluator_name", "course_title", "creation"],
		as_dict=True,
		order_by="date desc",
	)
	result = frappe.db.get_value(
		"LMS Certificate Evaluation",
		{"batch_name": batch, "member": member, "status": ["in", ["Pass", "Fail"]]},
		["status", "date", "evaluator_name"],
		as_dict=True,
		order_by="date desc",
	)
	certificate = frappe.db.get_value(
		"LMS Certificate",
		{"batch_name": batch, "member": member},
		["name", "course", "issue_date"],
		as_dict=True,
		order_by="issue_date desc",
	)
	return {"request": request, "result": result, "certificate": certificate}


ACTIVITY_LIMIT = 10


def _student_activity(student, courses, classes, assessments, quiz_attempts, evaluation) -> list[dict]:
	"""The member's latest events in the batch, each quiz attempt among them, newest first, ending
	with when they joined."""
	events = [
		{"kind": cls["status"], "title": cls["title"], "at": cls["joined_at"] or get_datetime(cls["date"])}
		for cls in classes
		if cls["status"] != "upcoming"
	]
	events += [
		{
			"kind": f"{row['type']}_{row['status']}",
			"title": row["title"],
			"score": row["score"],
			"at": row["at"],
		}
		for row in assessments
		if row["type"] != "quiz" and row["at"]
	]
	events += quiz_attempts
	events += [
		{"kind": "course_completed", "title": course["title"], "at": course["finished_at"]}
		for course in courses
		if course["finished_at"]
	]
	if evaluation["request"]:
		events.append(
			{
				"kind": "evaluation_requested",
				"title": evaluation["request"].course_title,
				"date": evaluation["request"].date,
				"at": evaluation["request"].creation,
			}
		)
	if evaluation["result"]:
		events.append(
			{
				"kind": f"evaluation_{evaluation['result'].status.lower()}",
				"title": None,
				"at": get_datetime(evaluation["result"].date),
			}
		)
	if evaluation["certificate"] and evaluation["certificate"].issue_date:
		events.append(
			{
				"kind": "certified",
				"title": evaluation["certificate"].name,
				"at": get_datetime(evaluation["certificate"].issue_date),
			}
		)
	events = sorted(
		(event for event in events if event["at"]), key=lambda event: get_datetime(event["at"]), reverse=True
	)
	return [*events[:ACTIVITY_LIMIT], {"kind": "joined", "title": None, "at": student["enrolled_on"]}]
