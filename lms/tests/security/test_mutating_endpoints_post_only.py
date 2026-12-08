# Copyright (c) 2026, Frappe and Contributors
# See license.txt

import importlib
import pkgutil

import frappe
from frappe.handler import execute_cmd, is_valid_http_method
from frappe.utils import set_request

from lms.lms.test_helpers import BaseTestUtils

# GET skips the CSRF check and rolls back only the database, so a mutating endpoint
# that accepts it runs from a cross-site link. Every whitelisted lms method must
# accept POST only, unless it is listed here as one that only reads.
READ_ONLY_ENDPOINTS = (
	"lms.lms.learner_access.get_names_for_mentions",
	"lms.command_palette.search_sqlite",
	"lms.lms.doctype.lms_batch.lms_batch.get_announcements",
	"lms.lms.access.assessment.get_assessment_authors",
	"lms.lms.access.assessment.get_assessment_access",
	"lms.lms.profile.get_badges",
	"lms.lms.branding.get_branding",
	"lms.lms.bulk_enrollment.get_bulk_enrollment_preview",
	"lms.lms.doctype.lms_certificate.lms_certificate.get_certification_details",
	"lms.lms.doctype.lms_course.lms_course.get_course_to_continue",
	"lms.lms.user.get_doc_permissions_many",
	"lms.lms.doctype.course_evaluator.course_evaluator.get_evaluator_details",
	"lms.lms.doctype.lms_live_class.lms_live_class.get_batch_live_classes",
	"lms.lms.dashboard.course.get_lesson_completion_stats",
	"lms.lms.user.get_member",
	"lms.lms.user.get_members",
	"lms.lms.page_meta.get_meta_info",
	"lms.lms.payments.get_new_gateway_fields",
	"lms.lms.notifications.get_notifications",
	"lms.lms.notifications.get_unread_notification_count",
	"lms.lms.discussion.can_join_room",
	"lms.lms.discussion.get_mentionable_people",
	"lms.lms.discussion.get_replies",
	"lms.lms.discussion.get_topics",
	"lms.lms.payments.get_payment_field_meta",
	"lms.lms.payments.get_payment_gateway_details",
	"lms.lms.profile.get_profile_details",
	"lms.lms.branding.get_pwa_manifest",
	"lms.lms.profile.get_streak_info",
	"lms.lms.doctype.lms_settings.lms_settings.get_system_preferences",
	"lms.lms.profile.get_user_certificates",
	"lms.lms.user.get_user_info",
	"lms.lms.payments.search_currencies",
	"lms.lms.people.search_users_by_role",
	"lms.lms.doctype.lms_settings.lms_settings.get_public_settings",
	"lms.lms.sidebar.get_sidebar_settings",
	"lms.lms.statistics.get_chart_data",
	"lms.lms.statistics.get_course_completion_data",
	"lms.lms.statistics.get_totals",
	"lms.unsplash.get_photos",
	# Link search queries.
	"lms.lms.doctype.course_evaluator.course_evaluator.search_evaluators",
	"lms.lms.user.search_users",
	"lms.lms.user.search_user_ids",
	"lms.lms.user.user_query",
	"lms.lms.doctype.lms_source.lms_source.search_sources",
	"lms.lms.bulk_enrollment.search_users_to_enroll",
	# Redirects to the stored start link.
	"lms.lms.doctype.lms_live_class.lms_live_class.start_live_class",
	# Redirects back to the MCP gateway, stores nothing.
	"lms.lms.connector.return_to_connector",
	# Course and batch dashboards: staff reads and file exports, nothing stored.
	"lms.lms.dashboard.batch.export_batch_analytics",
	"lms.lms.dashboard.batch.get_batch_analytics_preview",
	"lms.lms.dashboard.batch.get_batch_analytics_report",
	"lms.lms.dashboard.batch.get_batch_assessment_stats",
	"lms.lms.dashboard.batch.get_batch_class_attendance",
	"lms.lms.dashboard.batch.get_batch_dashboard_stats",
	"lms.lms.dashboard.batch.get_batch_feedback_list",
	"lms.lms.dashboard.batch.get_batch_student_detail",
	"lms.lms.dashboard.batch.get_batch_students",
	"lms.lms.dashboard.course.export_course_analytics",
	"lms.lms.dashboard.course.get_course_analytics_preview",
	"lms.lms.dashboard.course.get_course_analytics_report",
	"lms.lms.dashboard.course.get_course_assessment_stats",
	"lms.lms.dashboard.course.get_course_dashboard_stats",
	"lms.lms.dashboard.course.get_course_review_list",
	"lms.lms.dashboard.course.get_course_student_detail",
	"lms.lms.dashboard.course.get_course_students",
	"lms.lms.doctype.course_chapter.course_chapter.get_scorm_playback",
	"lms.lms.doctype.course_evaluator.course_evaluator.get_schedule",
	"lms.lms.doctype.course_lesson.course_lesson.serve_resource",
	"lms.lms.doctype.lms_batch.lms_batch.get_batch_timetable",
	"lms.lms.doctype.lms_certificate.lms_certificate.get_certification_categories",
	"lms.lms.doctype.lms_certificate.lms_certificate.get_certified_participants",
	"lms.lms.doctype.lms_certificate.lms_certificate.get_count_of_certified_members",
	"lms.lms.doctype.lms_question.lms_question.serve_question_resource",
	"lms.lms.doctype.lms_quiz.lms_quiz.get_question_bank",
	"lms.lms.doctype.lms_quiz.lms_quiz.get_question_meta",
	"lms.lms.doctype.lms_quiz.lms_quiz.get_quiz_violation_logs",
	"lms.lms.embeds.get_embed_settings",
	"lms.lms.onboarding.get_setup_state",
	"lms.lms.people.get_people_details",
	"lms.lms.people.search_people",
	"lms.lms.doctype.lms_batch.lms_batch.get_assessments",
	"lms.lms.doctype.lms_assignment.lms_assignment.get_assignment",
	"lms.lms.catalog.get_batch_categories",
	"lms.lms.catalog.get_batch_count",
	"lms.lms.doctype.lms_batch.lms_batch.get_batch_courses",
	"lms.lms.doctype.lms_batch.lms_batch.get_batch_details",
	"lms.lms.catalog.get_batches",
	"lms.lms.catalog.get_course_categories",
	"lms.lms.catalog.get_course_count",
	"lms.lms.doctype.lms_course.lms_course.get_course_details",
	"lms.lms.doctype.course_chapter.course_chapter.get_course_outline",
	"lms.lms.catalog.get_courses",
	"lms.lms.doctype.course_lesson.course_lesson.get_lesson",
	"lms.lms.doctype.course_lesson.course_lesson.get_lesson_creation_details",
	"lms.lms.doctype.lms_quiz.lms_quiz.get_quiz_with_questions",
	"lms.lms.doctype.lms_course.lms_course.get_related_courses",
	"lms.lms.doctype.lms_course_review.lms_course_review.get_reviews",
	"lms.raven_provider.get_raven_setup",
	"lms.job.doctype.job_opportunity.job_opportunity.get_job_details",
	"lms.job.doctype.job_opportunity.job_opportunity.get_job_form",
	"lms.job.doctype.job_opportunity.job_opportunity.get_job_opportunities",
	"lms.job.doctype.job_opportunity.job_opportunity.get_job_opportunities_count",
	# A learner's own records, read through LMS instead of REST.
	"lms.job.doctype.lms_job_application.lms_job_application.download_resume",
	"lms.job.doctype.lms_job_application.lms_job_application.get_applications",
	"lms.job.doctype.lms_job_application.lms_job_application.has_applied",
	"lms.lms.doctype.lms_assignment_submission.lms_assignment_submission.get_own_submission",
	"lms.lms.doctype.lms_assignment_submission.lms_assignment_submission.get_submission",
	"lms.lms.doctype.lms_batch_feedback.lms_batch_feedback.get_own_feedback",
	"lms.lms.doctype.lms_certificate_request.lms_certificate_request.get_upcoming_evaluations",
	"lms.lms.doctype.lms_course_review.lms_course_review.get_own_review",
	"lms.lms.doctype.lms_payment.lms_payment.get_billing_details",
	"lms.lms.doctype.lms_payment.lms_payment.get_order_summary",
	"lms.lms.doctype.lms_lesson_note.lms_lesson_note.get_notes",
	"lms.lms.doctype.lms_program.lms_program.get_program_details",
	"lms.lms.doctype.lms_program.lms_program.get_programs",
	"lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission.get_own_submission",
	"lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission.get_own_submission_count",
	"lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission.get_own_submissions",
	"lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission.get_submission",
	"lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission.get_exercise",
	# Scores outputs, stores nothing.
	"lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission.score_outputs",
	"lms.lms.doctype.lms_quiz_submission.lms_quiz_submission.get_own_attempts",
	# Courses built with AI and the home pages: reads. found_material and outcome_state also
	# record the flow server's latest turns, which the caller cannot steer; source_file opens a
	# cited document from a link, so it must stay a GET.
	"lms.lms.ai.api.ai_course_summary",
	"lms.lms.ai.api.ai_providers",
	"lms.lms.ai.api.course_learner_summary",
	"lms.lms.ai.api.current_course_name",
	"lms.lms.ai.api.example_content",
	"lms.lms.ai.api.found_material",
	"lms.lms.ai.api.get_ai_course",
	"lms.lms.ai.api.my_course_summary",
	"lms.lms.ai.api.outcome_state",
	"lms.lms.ai.api.roleplay_points",
	"lms.lms.ai.api.source_excerpt",
	"lms.lms.ai.api.source_file",
	"lms.lms.ai.api.speech_providers",
	"lms.lms.ai.api.spoken_names",
	"lms.lms.ai.api.transcription_available",
	"lms.lms.home.admin_home",
	"lms.lms.home.discover_home",
	"lms.lms.home.get_admin_evals",
	"lms.lms.home.get_admin_live_classes",
	"lms.lms.home.get_created_batches",
	"lms.lms.home.get_created_courses",
	"lms.lms.home.get_my_live_classes",
	"lms.lms.home.my_learning_home",
)

# Writes on GET because something outside LMS makes the request.
GET_WRITERS = (
	# Google's OAuth redirect lands here as a GET; the pending sign-in state guards it.
	"lms.lms.evaluator_calendar.google_calendar_callback",
)

# Spot checks that the derived set really holds the mutating endpoints.
KNOWN_MUTATING = (
	"lms.lms.outline.delete_chapter",
	"lms.lms.doctype.lms_batch.lms_batch.schedule_live_class",
	"lms.lms.doctype.lms_quiz.lms_quiz.submit_quiz",
	"lms.lms.user.sign_up",
)

# A read-only endpoint, so a check that refused GET for everything would go red here.
READ_ONLY_CONTROL = "lms.lms.doctype.lms_settings.lms_settings.get_public_settings"


def lms_whitelisted_methods() -> dict:
	"""Dotted path -> function for every whitelisted lms method. frappe.whitelisted
	fills as modules import, so import them all first."""
	import lms

	for module in pkgutil.walk_packages(lms.__path__, "lms."):
		leaf = module.name.rsplit(".", 1)[-1]
		if leaf.startswith("test_") or ".tests" in module.name or ".patches" in module.name:
			continue
		importlib.import_module(module.name)

	return {
		f"{fn.__module__}.{fn.__qualname__}": fn
		for fn in frappe.whitelisted
		if getattr(fn, "__module__", "").startswith("lms.")
	}


def accepts_only_post(fn) -> bool:
	return tuple(frappe.allowed_http_methods_for_whitelisted_func.get(fn, ())) == ("POST",)


class HttpMethodTestCase(BaseTestUtils):
	def _as_request(self, method, form_dict=None):
		previous_request = getattr(frappe.local, "request", None)
		previous_form_dict = frappe.local.form_dict
		set_request(method=method, path="/api/method/lms")
		frappe.local.form_dict = frappe._dict(form_dict or {})
		self.addCleanup(setattr, frappe.local, "form_dict", previous_form_dict)
		self.addCleanup(setattr, frappe.local, "request", previous_request)


class TestMutatingEndpointsArePostOnly(HttpMethodTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.endpoints = lms_whitelisted_methods()
		cls.mutating = {
			path: fn
			for path, fn in cls.endpoints.items()
			if path not in READ_ONLY_ENDPOINTS and path not in GET_WRITERS
		}

	def test_every_whitelisted_method_is_post_only_or_listed_as_a_reader(self):
		"""Mutating endpoints accepted GET, e.g. delete_chapter since #1132, and a hand-kept
		list of them missed new ones. Added for audit findings #27/#28."""
		for path, fn in self.mutating.items():
			with self.subTest(endpoint=path):
				self.assertTrue(
					accepts_only_post(fn),
					f"{path} accepts GET; add methods=['POST'] or, if it only reads, list it in READ_ONLY_ENDPOINTS",
				)

	def test_the_allowlists_name_live_get_endpoints(self):
		"""A stale or POST-only entry would hide the next endpoint added under that name."""
		for path in READ_ONLY_ENDPOINTS + GET_WRITERS:
			with self.subTest(endpoint=path):
				self.assertIn(path, self.endpoints)
				self.assertFalse(accepts_only_post(self.endpoints[path]))

	def test_the_derived_set_holds_the_known_mutating_endpoints(self):
		"""Sanity: an import walk that found nothing would pass the check above vacuously."""
		for path in KNOWN_MUTATING:
			with self.subTest(endpoint=path):
				self.assertIn(path, self.mutating)

	def test_get_is_refused_for_every_mutating_endpoint(self):
		self._as_request("GET")
		for path, fn in self.mutating.items():
			with self.subTest(endpoint=path):
				with self.assertRaises(frappe.PermissionError):
					is_valid_http_method(fn)

	def test_post_is_allowed_for_every_mutating_endpoint(self):
		"""Control: POST still passes, so the GET refusal is not blanket."""
		self._as_request("POST")
		for path, fn in self.mutating.items():
			with self.subTest(endpoint=path):
				is_valid_http_method(fn)

	def test_read_only_control_still_answers_get(self):
		"""Control: a read endpoint still answers GET."""
		self._as_request("GET")
		is_valid_http_method(frappe.get_attr(READ_ONLY_CONTROL))


class TestCrossSiteGetChangesNothing(HttpMethodTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._create_user(
			"frappe@example.com", "Frappe", "Admin", ["Course Creator", "Moderator"]
		)

	def _chapter_on_course(self):
		course = self._create_course()
		chapter = self._create_chapter(f"Chapter {frappe.generate_hash(length=6)}", course.name)
		self._create_chapter_reference(course.name, chapter.name)
		return chapter

	def test_author_get_to_delete_chapter_leaves_the_chapter(self):
		"""delete_chapter accepted GET since #1132.
		Added for audit finding #27."""
		chapter = self._chapter_on_course()
		frappe.set_user(self.instructor.name)
		self._as_request("GET", {"chapter": chapter.name})

		with self.assertRaises(frappe.PermissionError):
			execute_cmd("lms.lms.outline.delete_chapter")

		self.assertTrue(frappe.db.exists("Course Chapter", chapter.name))

	def test_author_post_to_delete_chapter_deletes_it(self):
		"""Control for the GET test above."""
		chapter = self._chapter_on_course()
		frappe.set_user(self.instructor.name)
		self._as_request("POST", {"chapter": chapter.name})

		execute_cmd("lms.lms.outline.delete_chapter")

		self.assertFalse(frappe.db.exists("Course Chapter", chapter.name))
