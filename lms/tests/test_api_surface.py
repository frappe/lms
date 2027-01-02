import importlib
import inspect
import json
import pkgutil
import re
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

import frappe
import frappe.share
from frappe.desk.form.utils import add_comment
from frappe.handler import execute_cmd, is_valid_http_method
from frappe.utils import add_days, nowdate, set_request

from lms.job.doctype.job_opportunity.job_opportunity import get_job_details
from lms.job.doctype.lms_job_application.lms_job_application import get_applications
from lms.lms.batches.announcements import get_announcements
from lms.lms.batches.details import get_batch_courses, get_batch_details
from lms.lms.catalog.batches import get_batches
from lms.lms.catalog.course import get_course_details, get_related_courses
from lms.lms.catalog.courses import get_courses
from lms.lms.certificates.issuing import get_certification_details
from lms.lms.discussions.threads import get_mentionable_people, get_replies
from lms.lms.doctype.lms_course_review.lms_course_review import get_reviews
from lms.lms.home.lists import get_admin_evals, get_admin_live_classes, get_my_live_classes
from lms.lms.lessons.page import get_lesson
from lms.lms.notifications import get_notifications
from lms.lms.profile import get_badges, get_profile_details, get_user_certificates
from lms.tests.test_helpers import BaseTestUtils

READ_ONLY_ENDPOINTS = (
	"lms.lms.trial_feedback.can_email_support",
	"lms.lms.learner_access.get_names_for_mentions",
	"lms.lms.learner_access.get_recipient_avatars",
	"lms.lms.learner_access.get_user_info_for_viewers",
	"lms.command_palette.search_sqlite",
	"lms.lms.batches.announcements.get_announcements",
	"lms.lms.access.assessment.get_assessment_authors",
	"lms.lms.access.assessment.get_assessment_access",
	"lms.lms.access.assessment.get_deletable_assessments",
	"lms.lms.profile.get_badges",
	"lms.lms.branding.get_branding",
	"lms.lms.certificates.issuing.get_certification_details",
	"lms.lms.certificates.issuing.get_default_template",
	"lms.lms.evaluations.requests.get_evaluation_attempts",
	"lms.lms.evaluations.requests.get_evaluation_outcome",
	"lms.lms.discussions.images.serve_image",
	"lms.lms.course_to_continue.get_course_to_continue",
	"lms.lms.evaluations.availability.get_evaluator_details",
	"lms.lms.dashboard.course.get_lesson_completion_stats",
	"lms.lms.users.members.get_member",
	"lms.lms.users.members.get_members",
	"lms.lms.page_meta.get_meta_info",
	"lms.lms.payments.gateways.get_new_gateway_fields",
	"lms.lms.notifications.get_notifications",
	"lms.lms.notifications.get_unread_notification_count",
	"lms.lms.discussions.threads.can_join_room",
	"lms.lms.discussions.threads.get_mentionable_people",
	"lms.lms.discussions.threads.get_replies",
	"lms.lms.discussions.threads.get_topics",
	"lms.lms.payments.gateways.get_payment_field_meta",
	"lms.lms.payments.gateways.get_payment_gateway_details",
	"lms.lms.profile.get_profile_details",
	"lms.lms.branding.get_pwa_manifest",
	"lms.lms.profile.get_streak_info",
	"lms.lms.doctype.lms_settings.lms_settings.get_disable_signup",
	"lms.lms.doctype.lms_settings.lms_settings.get_system_preferences",
	"lms.lms.profile.get_user_certificates",
	"lms.lms.users.session.get_user_info",
	"lms.lms.payments.gateways.search_currencies",
	"lms.lms.users.people_search.search_users_by_role",
	"lms.lms.doctype.lms_settings.lms_settings.get_public_settings",
	"lms.lms.sidebar.get_sidebar_settings",
	"lms.lms.statistics.get_chart_data",
	"lms.lms.statistics.get_course_completion_data",
	"lms.lms.statistics.get_totals",
	"lms.unsplash.get_photos",
	# Link search queries.
	"lms.lms.evaluations.availability.search_evaluators",
	"lms.lms.users.search.search_users",
	"lms.lms.users.search.search_user_ids",
	"lms.lms.users.search.user_query",
	"lms.lms.doctype.lms_source.lms_source.search_sources",
	# Redirects to the stored start link.
	"lms.lms.live_classes.classes.start_live_class",
	# Redirects back to the MCP gateway, stores nothing.
	"lms.lms.connector.return_to_connector",
	# Course and batch dashboards: staff reads and file exports, nothing stored.
	"lms.lms.dashboard.analytics.export_analytics",
	"lms.lms.dashboard.analytics.get_analytics_preview",
	"lms.lms.dashboard.analytics.get_analytics_report",
	"lms.lms.dashboard.batch.get_batch_dashboard_stats",
	"lms.lms.dashboard.batch.get_batch_feedback_list",
	"lms.lms.dashboard.batch_student.get_batch_student_detail",
	"lms.lms.dashboard.batch.get_batch_students",
	"lms.lms.dashboard.course.get_course_dashboard_stats",
	"lms.lms.dashboard.course.get_course_review_list",
	"lms.lms.dashboard.course_student.get_course_student_detail",
	"lms.lms.dashboard.course.get_course_students",
	"lms.lms.doctype.course_chapter.course_chapter.get_scorm_playback",
	"lms.lms.evaluations.availability.get_schedule",
	"lms.lms.doctype.course_lesson.course_lesson.serve_resource",
	"lms.lms.certificates.directory.get_certification_categories",
	"lms.lms.doctype.lms_question.lms_question.serve_question_resource",
	"lms.lms.quizzes.violations.get_quiz_violation_logs",
	"lms.lms.embeds.get_embed_settings",
	"lms.lms.onboarding.get_setup_state",
	"lms.lms.batches.assessments.get_assessments",
	"lms.lms.doctype.lms_assignment.lms_assignment.get_assignment",
	"lms.lms.batches.details.get_batch_courses",
	"lms.lms.batches.details.get_batch_details",
	"lms.lms.catalog.course.get_course_details",
	"lms.lms.doctype.course_chapter.course_chapter.get_course_outline",
	"lms.lms.catalog.courses.get_courses",
	"lms.lms.lessons.page.get_lesson",
	"lms.lms.lessons.page.get_lesson_creation_details",
	"lms.lms.doctype.lms_quiz.lms_quiz.get_quiz_with_questions",
	"lms.lms.catalog.course.get_related_courses",
	"lms.lms.doctype.lms_course_review.lms_course_review.get_reviews",
	"lms.raven_provider.get_raven_setup",
	"lms.job.doctype.job_opportunity.job_opportunity.get_job_details",
	"lms.job.doctype.job_opportunity.job_opportunity.get_job_form",
	# A learner's own records, read through LMS instead of REST.
	"lms.job.doctype.lms_job_application.lms_job_application.download_resume",
	"lms.job.doctype.lms_job_application.lms_job_application.get_applications",
	"lms.job.doctype.lms_job_application.lms_job_application.has_applied",
	"lms.lms.doctype.lms_assignment_submission.lms_assignment_submission.get_own_submission",
	"lms.lms.doctype.lms_assignment_submission.lms_assignment_submission.get_submission",
	"lms.lms.doctype.lms_batch_feedback.lms_batch_feedback.get_own_feedback",
	"lms.lms.doctype.lms_course_review.lms_course_review.get_own_review",
	"lms.lms.doctype.lms_payment.lms_payment.get_billing_details",
	"lms.lms.doctype.lms_payment.lms_payment.get_order_summary",
	"lms.lms.doctype.lms_lesson_note.lms_lesson_note.get_notes",
	"lms.lms.doctype.lms_program.lms_program.get_program_details",
	"lms.lms.doctype.lms_program.lms_program.get_program_list",
	"lms.lms.doctype.lms_program.lms_program.get_programs",
	"lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission.get_own_submission",
	"lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission.get_submission",
	"lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission.get_exercise",
	"lms.lms.doctype.lms_quiz_submission.lms_quiz_submission.can_grade_own_submission",
	"lms.lms.doctype.lms_quiz_submission.lms_quiz_submission.get_own_attempts",
	# Courses built with AI and the home pages: reads. source_file opens a cited document from a
	# link, so it must stay a GET.
	"lms.lms.ai.api.ai_providers",
	"lms.lms.ai.api.current_course_name",
	"lms.lms.ai.api.example_content",
	"lms.lms.ai.api.roleplay_points",
	# A lesson transcript from Flow, read with the session's read permission.
	"lms.lms.ai.api.session_entries",
	"lms.lms.ai.api.source_excerpt",
	"lms.lms.ai.api.source_file",
	"lms.lms.ai.api.speech_providers",
	"lms.lms.ai.api.spoken_names",
	"lms.lms.ai.api.transcription_available",
	"lms.lms.home.admin.admin_home",
	"lms.lms.home.learner.discover_home",
	"lms.lms.home.lists.get_admin_evals",
	"lms.lms.home.lists.get_admin_live_classes",
	"lms.lms.home.lists.get_created_courses",
	"lms.lms.home.lists.get_my_live_classes",
	"lms.lms.home.learner.my_learning_home",
)


# Writes on GET because something outside LMS makes the request.
GET_WRITERS = (
	# Google's OAuth redirect lands here as a GET; the pending sign-in state guards it.
	"lms.lms.evaluations.google_sign_in.google_calendar_callback",
	# The voice server checks a pass request here; the one-time code is used up on the first answer.
	"lms.lms.ai.voice.confirm_code",
)


def lms_whitelisted_methods() -> dict:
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

	def test_get_is_refused_for_every_mutating_endpoint(self):
		self._as_request("GET")
		for path, fn in self.mutating.items():
			with self.subTest(endpoint=path):
				with self.assertRaises(frappe.PermissionError):
					is_valid_http_method(fn)


class TestCrossSiteGetChangesNothing(HttpMethodTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._create_user(
			"frappe@example.com", "Frappe", "Admin", ["LMS Instructor", "Moderator"]
		)

	def _chapter_on_course(self):
		course = self._create_course()
		chapter = self._create_chapter(f"Chapter {frappe.generate_hash(length=6)}", course.name)
		self._create_chapter_reference(course.name, chapter.name)
		return chapter

	def test_author_get_to_delete_chapter_leaves_the_chapter(self):
		chapter = self._chapter_on_course()
		frappe.set_user(self.instructor.name)
		self._as_request("GET", {"chapter": chapter.name})

		with self.assertRaises(frappe.PermissionError):
			execute_cmd("lms.lms.lessons.editing.delete_chapter")

		self.assertTrue(frappe.db.exists("Course Chapter", chapter.name))


GUEST_BASELINE = Path(__file__).parent / "guest_endpoints.txt"


LEARNER_BASELINE = Path(__file__).parent / "learner_endpoints.txt"


DOCPERM_BASELINE = Path(__file__).parent / "docperms.json"


# Roles a self-signup user holds, or an author gets without an administrator.
WATCHED_ROLES = ("LMS Student", "LMS Instructor", "LMS Evaluator", "Moderator", "All", "Guest")


PTYPES = ("read", "write", "create", "delete", "submit", "cancel", "share", "report", "export")


ALL_METHODS = {"GET", "POST", "PUT", "DELETE"}


def guest_endpoints() -> dict:
	"""frappe.whitelist(allow_guest=True) records the function in frappe.guest_methods only."""
	lms_whitelisted_methods()
	return {
		f"{fn.__module__}.{fn.__qualname__}": fn
		for fn in frappe.guest_methods
		if getattr(fn, "__module__", "").startswith("lms.")
	}


def read_baseline(path: Path) -> set[str]:
	return {line for line in path.read_text().splitlines() if line and not line.startswith("#")}


def docperm_snapshot() -> dict:
	snapshot = {}
	for name in frappe.get_all("DocType", {"module": ("in", frappe.get_module_list("lms"))}, pluck="name"):
		roles = {}
		for perm in frappe.get_meta(name).permissions:
			granted = [ptype for ptype in PTYPES if perm.get(ptype)]
			if perm.role in WATCHED_ROLES and granted:
				roles[f"{perm.role}#{perm.permlevel}" + ("#if_owner" if perm.if_owner else "")] = granted
		if roles:
			snapshot[name] = roles
	return snapshot


class TestApiSurface(BaseTestUtils):
	def test_every_whitelisted_method_declares_its_http_methods(self):
		for path, fn in lms_whitelisted_methods().items():
			with self.subTest(endpoint=path):
				self.assertNotEqual(set(frappe.allowed_http_methods_for_whitelisted_func[fn]), ALL_METHODS)

	def test_the_guest_surface_is_reviewed_and_rate_limited(self):
		"""A new allow_guest endpoint must land in guest_endpoints.txt in the same commit."""
		found = guest_endpoints()
		self.assertIn(
			"lms.lms.users.signup.sign_up", found, "discovery found nothing; the check below proves nothing"
		)
		baseline = read_baseline(GUEST_BASELINE)
		self.assertEqual((sorted(set(found) - baseline), sorted(baseline - set(found))), ([], []))
		for path, fn in found.items():
			with self.subTest(endpoint=path):
				self.assertIn("rate_limit", inspect.getsource(inspect.unwrap(fn)).split("def ", 1)[0])

	@skipUnless(hasattr(frappe, "website_user_methods"), "Frappe v16 lets learners call every method")
	def test_learners_reach_only_the_reviewed_methods(self):
		"""A new @allow_learners method must land in learner_endpoints.txt in the same commit."""
		frappe.set_user(self._user("Surface Learner"))
		reachable = set()
		for path, fn in lms_whitelisted_methods().items():
			try:
				frappe.is_whitelisted(fn)
				reachable.add(path)
			except frappe.PermissionError:
				pass
		baseline = read_baseline(LEARNER_BASELINE)
		found = reachable - set(guest_endpoints())
		self.assertEqual((sorted(found - baseline), sorted(baseline - found)), ([], []))
		for fn in (frappe.share.add, add_comment):
			with self.subTest(method=fn.__name__), self.assertRaises(frappe.PermissionError):
				frappe.is_whitelisted(fn)

	def test_low_privilege_docperms_match_the_reviewed_snapshot(self):
		self.assertEqual(set(frappe.get_module_list("lms")), {"LMS", "Job"})
		self.assertEqual(docperm_snapshot(), json.loads(DOCPERM_BASELINE.read_text()))


class TestUserEmailDisclosure(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.hash = hash

		frappe.db.set_single_value("LMS Settings", "allow_guest_access", 1)
		frappe.clear_document_cache("LMS Settings", "LMS Settings")
		country_patch = patch("lms.lms.pricing.get_country_code", return_value=None)
		country_patch.start()
		cls.addClassCleanup(country_patch.stop)

		cls.instructor = cls._create_user(
			f"ued-instr-{hash}@example.com", "Ivy", "Instr", ["LMS Instructor"]
		).name
		cls.evaluator = cls._create_user(
			f"ued-eval-{hash}@example.com", "Eve", "Eval", ["LMS Evaluator"]
		).name
		cls.moderator = cls._create_user(f"ued-mod-{hash}@example.com", "Mo", "Derator", ["Moderator"]).name
		cls.system_manager = cls._create_user(
			f"ued-sm-{hash}@example.com", "Sys", "Man", ["System Manager"], user_type="System User"
		).name
		cls.student = cls._create_user(f"ued-stud-{hash}@example.com", "Sam", "Stud", ["LMS Student"]).name
		cls.other = cls._create_user(f"ued-other-{hash}@example.com", "Ola", "Other", ["LMS Student"]).name
		cls.other_username = frappe.db.get_value("User", cls.other, "username")

		cls.course = cls._create_course(f"Email Disclosure {hash}", instructor=cls.instructor).name
		related = cls._create_course(f"Email Disclosure Related {hash}", instructor=cls.instructor).name
		frappe.get_doc(
			{
				"doctype": "Related Courses",
				"parent": cls.course,
				"parenttype": "LMS Course",
				"parentfield": "related_courses",
				"course": related,
			}
		).insert()
		chapter = cls._create_chapter(f"Chapter {hash}", cls.course).name
		cls.lesson = cls._create_lesson(f"Lesson {hash}", chapter, cls.course).name
		cls._create_chapter_reference(cls.course, chapter)
		cls._create_lesson_reference(chapter, cls.lesson)
		cls._create_enrollment(cls.student, cls.course)
		cls._create_enrollment(cls.other, cls.course)
		cls._add_rating(cls.course, cls.other, 0.8, "Good course")

		cls._create_evaluator(cls.evaluator)
		cls.batch = cls._create_batch(
			cls.course,
			instructor=cls.instructor,
			title=f"Email Disclosure Batch {hash}",
			evaluator=cls.evaluator,
		).name
		cls._create_batch_enrollment(cls.student, cls.batch)
		cls._create_batch_enrollment(cls.other, cls.batch)

		cls.job = cls._insert_raw(
			"Job Opportunity",
			owner=cls.other,
			job_title=f"Job {hash}",
			location="Remote",
			country="India",
			type="Full Time",
			work_mode="Remote",
			status="Open",
			description="A job",
			company_name="Acme",
			company_website="https://example.com",
			company_logo="/files/logo.png",
			company_email_address="jobs@example.com",
		)
		cls.topic = cls._insert_raw(
			"Discussion Topic",
			owner=cls.other,
			title=f"Topic {hash}",
			reference_doctype="LMS Batch",
			reference_docname=cls.batch,
		)
		cls._insert_raw("Discussion Reply", owner=cls.other, topic=cls.topic, reply="A question")
		cls._insert_raw(
			"Communication",
			subject="Hello",
			content="Welcome",
			communication_type="Communication",
			communication_medium="Email",
			sent_or_received="Sent",
			sender=cls.instructor,
			sender_full_name="Ivy Instr",
			recipients=cls.instructor,
			cc=cls.other,
			reference_doctype="LMS Batch",
			reference_name=cls.batch,
		)
		cls._insert_raw(
			"LMS Live Class",
			owner=cls.moderator,
			title="Live",
			date=add_days(nowdate(), 1),
			time="10:00:00",
			duration=30,
			timezone="Asia/Kolkata",
			host=cls.instructor,
			batch_name=cls.batch,
		)
		frappe.get_doc(
			{
				"doctype": "Course Instructor",
				"parent": cls.batch,
				"parenttype": "LMS Batch",
				"parentfield": "instructors",
				"instructor": cls.moderator,
				"idx": 2,
			}
		).insert()
		cls._insert_raw(
			"LMS Badge Assignment",
			member=cls.other,
			badge=f"Badge {hash}",
			issued_on=nowdate(),
			badge_image="/files/badge.png",
			badge_description="A badge",
		)
		cls._insert_raw(
			"Notification Log",
			subject="Hello",
			for_user=cls.student,
			from_user=cls.other,
			type="Alert",
		)
		cls._insert_raw(
			"LMS Certificate Request",
			course=cls.course,
			member=cls.other,
			member_name="Ola Other",
			evaluator=cls.evaluator,
			date=add_days(nowdate(), 2),
			start_time="10:00:00",
			end_time="11:00:00",
			status="Upcoming",
		)
		cls.application = cls._insert_raw(
			"LMS Job Application", owner=cls.student, user=cls.student, job=cls.job
		)
		cls.certificate = cls._insert_raw(
			"LMS Certificate",
			member=cls.other,
			course=cls.course,
			issue_date=nowdate(),
			published=1,
			template="Certificate",
		)

	@classmethod
	def _insert_raw(cls, doctype, owner="Administrator", **fields):
		doc = frappe.get_doc({"doctype": doctype, **fields})
		doc.name = frappe.generate_hash(length=10)
		doc.db_insert()
		# Frappe stamps the session user as owner on insert, whatever the doc says.
		frappe.db.set_value(doctype, doc.name, "owner", owner, update_modified=False)
		return doc.name

	def _as(self, user, fn):
		frappe.set_user(user)
		try:
			return fn()
		finally:
			frappe.set_user("Administrator")

	def _payload(self, user, fn):
		return json.dumps(self._as(user, fn), default=str)

	def _endpoints(self):
		return {
			"get_course_details": lambda: get_course_details(self.course),
			"get_courses": lambda: get_courses(limit_page_length=500),
			"get_related_courses": lambda: get_related_courses(self.course),
			"get_batch_details": lambda: get_batch_details(self.batch),
			"get_batch_courses": lambda: get_batch_courses(self.batch),
			"get_batches": lambda: get_batches(limit_page_length=500),
			"get_reviews": lambda: get_reviews(self.course),
			"get_job_details": lambda: get_job_details(self.job),
			"get_lesson": lambda: get_lesson(self.course, 1, 1),
			"get_profile_details": lambda: get_profile_details(self.other_username),
			"get_badges": lambda: get_badges(self.other_username),
			"get_user_certificates": lambda: get_user_certificates(self.other_username),
			"get_replies": lambda: get_replies(self.topic),
			"get_announcements": lambda: get_announcements(self.batch),
			"get_my_live_classes": get_my_live_classes,
			"get_admin_live_classes": get_admin_live_classes,
			"get_admin_evals": get_admin_evals,
			"get_notifications": get_notifications,
			"get_applications": lambda: get_applications(self.job),
			"get_certification_details": lambda: get_certification_details(self.course),
			"get_mentionable_people": lambda: get_mentionable_people("LMS Batch", self.batch),
		}

	def _callers(self):
		return {
			"guest": "Guest",
			"student": self.student,
			"other_student": self.other,
			"course_creator": self.instructor,
			"batch_evaluator": self.evaluator,
			"moderator": self.moderator,
			"system_manager": self.system_manager,
			"administrator": "Administrator",
		}

	def test_no_caller_gets_another_users_email(self):
		emails = {
			self.student,
			self.other,
			self.instructor,
			self.evaluator,
			self.moderator,
			self.system_manager,
		}
		for kind, caller in self._callers().items():
			for name, fn in self._endpoints().items():
				with self.subTest(caller=kind, endpoint=name):
					try:
						payload = self._payload(caller, fn)
					except (frappe.PermissionError, frappe.ValidationError):
						# Some refusals raise a plain ValidationError; a refusal carries no payload.
						continue
					for email in emails - {caller}:
						self.assertNotIn(email, payload)

	def test_the_response_shape_is_the_same_for_every_role(self):
		def keys(caller):
			course = self._as(caller, lambda: get_course_details(self.course))
			batch = self._as(caller, lambda: get_batch_details(self.batch))
			return (set(course["instructors"][0]), set(batch["courses"][0]), set(batch) - {"can_manage"})

		guest = keys("Guest")
		for kind in ("student", "moderator", "system_manager", "administrator"):
			with self.subTest(caller=kind):
				self.assertEqual(keys(self._callers()[kind]), guest)


DOTTED_PATH = re.compile(r"^(lms|frappe)(\.\w+)+$")


def dotted_paths(value: object) -> set[str]:
	"""Every `lms.x.y` or `frappe.x.y` string in a hooks value, keys included."""
	if isinstance(value, str):
		return {value} if DOTTED_PATH.match(value) and not value.endswith((".js", ".css")) else set()
	if isinstance(value, dict):
		return dotted_paths(list(value)) | dotted_paths(list(value.values()))
	if isinstance(value, list | tuple | set):
		return set().union(*(dotted_paths(item) for item in value))
	return set()


def resolves(path: str) -> bool:
	try:
		frappe.get_attr(path)
	except (ImportError, AttributeError):
		return False
	return True


class TestHooksAndPatches(BaseTestUtils):
	"""A misspelt path fails only when its event fires: a nightly job, a migrate, one doctype's save."""

	def test_every_path_a_hook_names_resolves(self):
		from lms import hooks

		paths = dotted_paths(
			{name: value for name, value in vars(hooks).items() if not name.startswith("__")}
		)
		self.assertGreater(len(paths), 100)
		self.assertEqual(sorted(path for path in paths if not resolves(path)), [])

	def test_every_patch_has_a_module_that_runs(self):
		lines = Path(frappe.get_app_path("lms", "patches.txt")).read_text().splitlines()
		patches = [line.split("#")[0].strip() for line in lines]
		modules = [line.split()[0] for line in patches if line.startswith("lms.")]
		self.assertGreater(len(modules), 100)
		self.assertEqual([name for name in modules if not resolves(f"{name}.execute")], [])
