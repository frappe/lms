from typing import TYPE_CHECKING

import frappe
from frappe.model.document import Document

from lms.lms.ai import setup

if TYPE_CHECKING:
	from lms.job.doctype.job_opportunity.job_opportunity import JobOpportunity
	from lms.job.doctype.lms_job_application.lms_job_application import LMSJobApplication
	from lms.lms.discussions.threads import LMSDiscussionReply, LMSDiscussionTopic
	from lms.lms.doctype.chapter_reference.chapter_reference import ChapterReference
	from lms.lms.doctype.course_chapter.course_chapter import CourseChapter
	from lms.lms.doctype.course_instructor.course_instructor import CourseInstructor
	from lms.lms.doctype.course_lesson.course_lesson import CourseLesson
	from lms.lms.doctype.evaluator_schedule.evaluator_schedule import EvaluatorSchedule
	from lms.lms.doctype.function.function import Function
	from lms.lms.doctype.industry.industry import Industry
	from lms.lms.doctype.lesson_reference.lesson_reference import LessonReference
	from lms.lms.doctype.lms_assessment.lms_assessment import LMSAssessment
	from lms.lms.doctype.lms_assignment.lms_assignment import LMSAssignment
	from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import LMSAssignmentSubmission
	from lms.lms.doctype.lms_badge.lms_badge import LMSBadge
	from lms.lms.doctype.lms_badge_assignment.lms_badge_assignment import LMSBadgeAssignment
	from lms.lms.doctype.lms_batch.lms_batch import LMSBatch
	from lms.lms.doctype.lms_batch_enrollment.lms_batch_enrollment import LMSBatchEnrollment
	from lms.lms.doctype.lms_batch_feedback.lms_batch_feedback import LMSBatchFeedback
	from lms.lms.doctype.lms_category.lms_category import LMSCategory
	from lms.lms.doctype.lms_certificate.lms_certificate import LMSCertificate
	from lms.lms.doctype.lms_certificate_evaluation.lms_certificate_evaluation import LMSCertificateEvaluation
	from lms.lms.doctype.lms_certificate_request.lms_certificate_request import LMSCertificateRequest
	from lms.lms.doctype.lms_coupon.lms_coupon import LMSCoupon
	from lms.lms.doctype.lms_course.lms_course import LMSCourse
	from lms.lms.doctype.lms_course_interest.lms_course_interest import LMSCourseInterest
	from lms.lms.doctype.lms_course_progress.lms_course_progress import LMSCourseProgress
	from lms.lms.doctype.lms_course_review.lms_course_review import LMSCourseReview
	from lms.lms.doctype.lms_enrollment.lms_enrollment import LMSEnrollment
	from lms.lms.doctype.lms_google_meet_settings.lms_google_meet_settings import LMSGoogleMeetSettings
	from lms.lms.doctype.lms_lesson_assessment.lms_lesson_assessment import LMSLessonAssessment
	from lms.lms.doctype.lms_lesson_evidence.lms_lesson_evidence import LMSLessonEvidence
	from lms.lms.doctype.lms_lesson_note.lms_lesson_note import LMSLessonNote
	from lms.lms.doctype.lms_live_class.lms_live_class import LMSLiveClass
	from lms.lms.doctype.lms_live_class_participant.lms_live_class_participant import LMSLiveClassParticipant
	from lms.lms.doctype.lms_payment.lms_payment import LMSPayment
	from lms.lms.doctype.lms_program.lms_program import LMSProgram
	from lms.lms.doctype.lms_program_member.lms_program_member import LMSProgramMember
	from lms.lms.doctype.lms_programming_exercise.lms_programming_exercise import LMSProgrammingExercise
	from lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission import (
		LMSProgrammingExerciseSubmission,
	)
	from lms.lms.doctype.lms_question.lms_question import LMSQuestion
	from lms.lms.doctype.lms_quiz.lms_quiz import LMSQuiz
	from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import LMSQuizAttempt
	from lms.lms.doctype.lms_quiz_question.lms_quiz_question import LMSQuizQuestion
	from lms.lms.doctype.lms_quiz_submission.lms_quiz_submission import LMSQuizSubmission
	from lms.lms.doctype.lms_scorm_package.lms_scorm_package import LMSSCORMPackage
	from lms.lms.doctype.lms_settings.lms_settings import LMSSettings
	from lms.lms.doctype.lms_source.lms_source import LMSSource
	from lms.lms.doctype.lms_video_watch_duration.lms_video_watch_duration import LMSVideoWatchDuration
	from lms.lms.doctype.lms_zoom_settings.lms_zoom_settings import LMSZoomSettings
	from lms.lms.doctype.related_courses.related_courses import RelatedCourses


# The event the LMS pages of the user Flow acts for listen to.
FLOW_CHANGE_EVENT = "lms_flow_change"
# The fields a record's LMS page is addressed by besides its name (frontend/src/utils/recordRoutes.ts).
ROUTE_FIELDS = ("course", "batch", "batch_name", "assignment", "exercise", "username")


def is_flow_request() -> bool:
	"""Whether Flow's agent is acting for the user in this request (frappe.auth.set_agent)."""
	agent = frappe.session.data.get("agent") if frappe.session else None
	return bool(agent) and agent.get("via") == "Flow"


def in_learner_conversation() -> bool:
	"""Whether Flow acts in a learner's own lesson or role-play. What it writes
	there is the learner's progress, not work to show them on another page."""
	agent = frappe.session.data.get("agent") or {}
	if agent.get("reference_doctype") != "Flow Session" or not agent.get("reference_name"):
		return False
	return frappe.db.get_value("Flow Session", agent["reference_name"], "agent") in (
		setup.TUTOR,
		setup.ROLE_PLAY,
		setup.GRADER,
	)


def publish_flow_change(doc: Document, method: str | None = None) -> None:
	"""Tells the LMS pages of the user Flow acts for which record it changed, so they refresh or open it."""
	if doc.meta.istable or not is_flow_request() or frappe.get_doctype_app(doc.doctype) != "lms":
		return
	if in_learner_conversation():
		return
	frappe.publish_realtime(
		FLOW_CHANGE_EVENT,
		{
			"doctype": doc.doctype,
			"name": doc.name,
			"deleted": method == "on_trash",
			"values": {field: getattr(doc, field) for field in ROUTE_FIELDS if getattr(doc, field, None)},
		},
		user=frappe.session.user,
		after_commit=True,
	)
