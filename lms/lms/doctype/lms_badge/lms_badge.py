# Copyright (c) 2024, Frappe and contributors
# For license information, please see license.txt

import json
from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.locking import locked_count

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


class LMSBadge(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		condition: DF.Code
		description: DF.SmallText
		enabled: DF.Check
		event: DF.Literal["New", "Value Change", "Manual Assignment"]
		field_to_check: DF.Literal[None]
		grant_only_once: DF.Check
		image: DF.AttachImage
		reference_doctype: DF.Link
		title: DF.Data
		user_field: DF.Literal[None]
	# end: auto-generated types

	def on_update(self) -> None:
		if self.event == "Manual Assignment" and self.condition:
			try:
				json.loads(self.condition)
			except ValueError:
				frappe.throw(_("Condition must be in valid JSON format."))
		elif self.condition:
			# Syntax check only: the code object is discarded, and the condition runs
			# through frappe.safe_eval. ast.parse would be looser than the compiler.
			try:
				compile(self.condition, "<string>", "eval")  # nosemgrep
			except Exception:
				frappe.throw(_("Condition must be valid python code."))

		self.clear_badge_map()

	def on_trash(self) -> None:
		self.clear_badge_map()

	def clear_badge_map(self) -> None:
		doctypes = {self.reference_doctype}
		if before := self.get_doc_before_save():
			doctypes.add(before.reference_doctype)
		for doctype in doctypes:
			frappe.cache_manager.clear_doctype_map("LMS Badge", doctype)

	def apply(self, doc: Document) -> None:
		member = doc.get(self.user_field)
		if member and self.rule_condition_satisfied(doc):
			award(self, member)

	def rule_condition_satisfied(self, doc: Document) -> bool:
		if self.event == "Manual Assignment" or not self.condition:
			return False

		doc_before_save = doc.get_doc_before_save()
		if self.event == "New" and doc_before_save is not None:
			return False

		if not eval_condition(doc, self.condition):
			return False

		if self.event == "Value Change" and doc_before_save is not None:
			return not eval_condition(doc_before_save, self.condition)

		return True


def award(doc: LMSBadge, member: str) -> str | None:
	once = doc.grant_only_once or doc.event == "Value Change"
	if once:
		frappe.db.get_value("LMS Badge", doc.name, "name", for_update=True)
		if frappe.db.exists(
			"LMS Badge Assignment",
			{"badge": doc.name, "member": member},
		):
			return

	frappe.db.savepoint("badge_award")
	assignment = frappe.new_doc("LMS Badge Assignment")
	assignment.update(
		{
			"badge": doc.name,
			"member": member,
			"issued_on": frappe.utils.now(),
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - award() is not reachable directly by a user
	assignment.save(ignore_permissions=True)
	# The check above reads a snapshot that misses an award committed while this one waited on the lock.
	if once and locked_count("LMS Badge Assignment", {"badge": doc.name, "member": member}) > 1:
		frappe.db.rollback(save_point="badge_award")
		return None
	return assignment.name


def eval_condition(doc: Document, condition: str) -> bool:
	return condition and frappe.safe_eval(condition, None, {"doc": doc.as_dict()})


@frappe.whitelist(methods=["POST"])
def assign_badge(badge_name: str) -> str | None:
	"""Award a Manual Assignment badge to every match of its condition. Needs write on the badge."""
	badge = frappe.get_doc("LMS Badge", badge_name)
	badge.check_permission("write")
	if badge.event != "Manual Assignment":
		return None

	docs = frappe.get_all(
		badge.reference_doctype, filters=json.loads(badge.condition), fields=["name", badge.user_field]
	)
	assignments = [award(badge, doc.get(badge.user_field)) for doc in docs]
	return "success" if any(assignments) else "failed"


def process_badges(doc: Document, state: str) -> None:
	if (
		frappe.flags.in_patch
		or frappe.flags.in_install
		or frappe.flags.in_migrate
		or frappe.flags.in_import
		or frappe.flags.in_setup_wizard
	):
		return

	for d in frappe.cache_manager.get_doctype_map(
		"LMS Badge", doc.doctype, dict(reference_doctype=doc.doctype, enabled=1)
	):
		apply_badge(d.get("name"), doc)


def apply_badge(badge_name: str, doc: Document) -> None:
	"""Award one badge for `doc` without letting a badge error fail the save of `doc`."""
	savepoint = f"lms_badge_{frappe.generate_hash(length=10)}"
	messages = len(frappe.local.message_log)
	frappe.db.savepoint(savepoint)
	try:
		badge = frappe.get_doc("LMS Badge", badge_name)
		if badge.enabled:
			badge.apply(doc)
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		del frappe.local.message_log[messages:]
		frappe.log_error(
			title=f"Could not award badge {badge_name} for {doc.doctype} {doc.name}",
			reference_doctype=doc.doctype,
			reference_name=doc.name,
		)
	else:
		frappe.db.release_savepoint(savepoint)
