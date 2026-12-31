import frappe

from . import __version__ as app_version  # noqa: F401 - read by Frappe

app_name = "frappe_lms"
app_title = "Learning"
app_publisher = "Frappe"
app_description = "Open Source Learning Management System built with Frappe Framework"
app_icon_url = "/assets/lms/images/lms-logo.png"
app_icon_title = "Learning"
app_icon_route = "/lms"
app_color = "grey"
app_email = "jannat@frappe.io"
app_license = "AGPL"
required_apps = ["frappe/payments"]

# Frappe gives new users a random ID. The tests still use a user's email as their ID, so new
# test users keep it; see frappe/frappe#47933.
email_as_user_id_in_tests = True


def get_lms_path() -> str:
	"""Bench-wide: read once at import. Set lms_path in common_site_config.json."""
	path = "lms"
	if frappe.conf and frappe.conf.get("lms_path"):
		path = frappe.conf.get("lms_path")
	return path.strip("/")


after_install = [
	"lms.install.after_install",
	"lms.lms.connector.ensure_gateway_client",
	"lms.lms.doctype.lms_settings.lms_settings.link_payment_gateway",
]
after_sync = "lms.install.after_sync"
before_uninstall = "lms.install.before_uninstall"
# On Frappe Cloud, the owner's first login finishes the desk wizard from the region saved at
# sign-up, so they land in Learning's own setup page instead.
setup_wizard_auto_complete = True
# Runs after every setup, including one finished at login on Frappe Cloud, without forcing
# the desk wizard the way setup_wizard_complete would.
setup_wizard_success = "lms.demo.demo_data.create_demo_data"

# Who may invite through the framework's User Invitation, and the roles they can give.
_invitable_roles = ["Moderator", "LMS Instructor", "LMS Evaluator", "LMS Student"]
user_invitation = {
	"allowed_roles": {"System Manager": _invitable_roles, "Moderator": _invitable_roles},
}
after_migrate = [
	"lms.lms.doctype.lms_payment.lms_payment.add_unique_payment_id_constraint",
	"lms.lms.doctype.lms_settings.lms_settings.link_payment_gateway",
	"lms.lms.ai.setup.ensure_learner_access",
	# Agent prompts and tool lists live in code; a deploy must roll them out without an admin action.
	"lms.lms.ai.setup.refresh_agents",
	# Both seeders are create-if-absent: a built-in added later reaches existing sites.
	"lms.lms.sidebar.seed_sidebar_items",
	"lms.lms.docperm_shadow.warn_about_shadowed_permlevels",
	# Also on migrate: a site that already has Learning gets the client from an update, and a
	# changed `mcp_gateway_url` is picked up. It returns early when the client is current.
	"lms.lms.connector.ensure_gateway_client",
	"lms.lms.discussions.access.add_discussion_indexes",
	# Site backups keep a package's ZIP, not its extracted folder; a restore rebuilds it.
	"lms.lms.scorm.package.rebuild_missing",
]

# /files/ never reaches the page renderers, so the old /files/scorm/ package URLs redirect here.
before_request = ["lms.lms.scorm.serve.redirect_old_file_urls"]

# Permissions
# -----------
# Permissions evaluated in scripted ways

# User Link searches match the full name or username unless the user may read User.
standard_queries = {
	"User": "lms.lms.users.search.user_query",
	"LMS Source": "lms.lms.doctype.lms_source.lms_source.search_sources",
}

permission_query_conditions = {
	"Notification Log": "lms.lms.learner_access.get_hidden_query_conditions",
	"Tag": "lms.lms.learner_access.get_hidden_query_conditions",
	"Event": "lms.lms.learner_access.get_hidden_query_conditions",
	"File": "lms.lms.access.files.get_file_query_conditions",
	"Discussion Topic": "lms.lms.discussions.access.get_topic_query_conditions",
	"Discussion Reply": "lms.lms.discussions.access.get_reply_query_conditions",
	"LMS Course": "lms.lms.doctype.lms_course.lms_course.get_permission_query_conditions",
	"Course Chapter": "lms.lms.doctype.course_chapter.course_chapter.get_permission_query_conditions",
	"LMS SCORM Package": "lms.lms.doctype.lms_scorm_package.lms_scorm_package.get_permission_query_conditions",
	"LMS Course Progress": "lms.lms.doctype.lms_course_progress.lms_course_progress.get_permission_query_conditions",
	"LMS Video Watch Duration": "lms.lms.doctype.lms_video_watch_duration.lms_video_watch_duration.get_permission_query_conditions",
	"LMS Course Review": "lms.lms.doctype.lms_course_review.lms_course_review.get_permission_query_conditions",
	"LMS Enrollment": "lms.lms.doctype.lms_enrollment.lms_enrollment.get_permission_query_conditions",
	"LMS Certificate": "lms.lms.doctype.lms_certificate.lms_certificate.get_permission_query_conditions",
	"LMS Certificate Request": "lms.lms.doctype.lms_certificate_request.lms_certificate_request.get_permission_query_conditions",
	"LMS Live Class": "lms.lms.doctype.lms_live_class.lms_live_class.get_permission_query_conditions",
	"LMS Live Class Participant": "lms.lms.doctype.lms_live_class_participant.lms_live_class_participant.get_permission_query_conditions",
	"LMS Batch": "lms.lms.doctype.lms_batch.lms_batch.get_permission_query_conditions",
	"LMS Program": "lms.lms.doctype.lms_program.lms_program.get_permission_query_conditions",
	"Course Lesson": "lms.lms.doctype.course_lesson.course_lesson.get_permission_query_conditions",
	"LMS Certificate Evaluation": "lms.lms.doctype.lms_certificate_evaluation.lms_certificate_evaluation.get_permission_query_conditions",
	"LMS Batch Enrollment": "lms.lms.doctype.lms_batch_enrollment.lms_batch_enrollment.get_permission_query_conditions",
	"LMS Batch Feedback": "lms.lms.doctype.lms_batch_feedback.lms_batch_feedback.get_permission_query_conditions",
	"LMS Quiz": "lms.lms.doctype.lms_quiz.lms_quiz.get_permission_query_conditions",
	"LMS Assignment": "lms.lms.doctype.lms_assignment.lms_assignment.get_permission_query_conditions",
	"LMS Programming Exercise": "lms.lms.doctype.lms_programming_exercise.lms_programming_exercise.get_permission_query_conditions",
	"LMS Question": "lms.lms.doctype.lms_question.lms_question.get_permission_query_conditions",
	"LMS Quiz Submission": "lms.lms.doctype.lms_quiz_submission.lms_quiz_submission.get_permission_query_conditions",
	"LMS Quiz Violation Log": "lms.lms.doctype.lms_quiz_violation_log.lms_quiz_violation_log.get_permission_query_conditions",
	"LMS Assignment Submission": "lms.lms.doctype.lms_assignment_submission.lms_assignment_submission.get_permission_query_conditions",
	"LMS Programming Exercise Submission": "lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission.get_permission_query_conditions",
}

has_permission = {
	"Notification Log": "lms.lms.learner_access.has_hidden_permission",
	"Tag": "lms.lms.learner_access.has_hidden_permission",
	"Event": "lms.lms.learner_access.has_hidden_permission",
	"Flow Session": "lms.lms.ai.setup.flow_session_has_permission",
	"Discussion Topic": "lms.lms.discussions.access.has_permission",
	"Discussion Reply": "lms.lms.discussions.access.has_permission",
	"LMS Course": "lms.lms.doctype.lms_course.lms_course.has_permission",
	"Course Chapter": "lms.lms.doctype.course_chapter.course_chapter.has_permission",
	"LMS SCORM Package": "lms.lms.doctype.lms_scorm_package.lms_scorm_package.has_permission",
	"LMS Course Progress": "lms.lms.doctype.lms_course_progress.lms_course_progress.has_permission",
	"LMS Video Watch Duration": "lms.lms.doctype.lms_video_watch_duration.lms_video_watch_duration.has_permission",
	"LMS Course Review": "lms.lms.doctype.lms_course_review.lms_course_review.has_permission",
	"LMS Enrollment": "lms.lms.doctype.lms_enrollment.lms_enrollment.has_permission",
	"LMS Live Class": "lms.lms.doctype.lms_live_class.lms_live_class.has_permission",
	"LMS Live Class Participant": "lms.lms.doctype.lms_live_class_participant.lms_live_class_participant.has_permission",
	"LMS Batch": "lms.lms.doctype.lms_batch.lms_batch.has_permission",
	"LMS Program": "lms.lms.doctype.lms_program.lms_program.has_permission",
	"LMS Certificate": "lms.lms.doctype.lms_certificate.lms_certificate.has_permission",
	"LMS Certificate Request": "lms.lms.doctype.lms_certificate_request.lms_certificate_request.has_permission",
	"Course Lesson": "lms.lms.doctype.course_lesson.course_lesson.has_permission",
	"LMS Certificate Evaluation": "lms.lms.doctype.lms_certificate_evaluation.lms_certificate_evaluation.has_permission",
	"LMS Batch Enrollment": "lms.lms.doctype.lms_batch_enrollment.lms_batch_enrollment.has_permission",
	"LMS Batch Feedback": "lms.lms.doctype.lms_batch_feedback.lms_batch_feedback.has_permission",
	"File": "lms.lms.access.lesson.file_has_permission",
	"LMS Quiz": "lms.lms.doctype.lms_quiz.lms_quiz.has_permission",
	"LMS Assignment": "lms.lms.doctype.lms_assignment.lms_assignment.has_permission",
	"LMS Programming Exercise": "lms.lms.doctype.lms_programming_exercise.lms_programming_exercise.has_permission",
	"LMS Question": "lms.lms.doctype.lms_question.lms_question.has_permission",
	"LMS Quiz Submission": "lms.lms.doctype.lms_quiz_submission.lms_quiz_submission.has_permission",
	"LMS Quiz Violation Log": "lms.lms.doctype.lms_quiz_violation_log.lms_quiz_violation_log.has_permission",
	"LMS Assignment Submission": "lms.lms.doctype.lms_assignment_submission.lms_assignment_submission.has_permission",
	"LMS Programming Exercise Submission": "lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission.has_permission",
}

# DocType Class
# ---------------
# Override standard doctype classes

# nosemgrep: override-doctype-class - each extends the frappe class: Discussion Topic keeps its reference fixed, Discussion Reply sanitises its HTML
override_doctype_class = {
	"Discussion Topic": "lms.lms.discussions.threads.LMSDiscussionTopic",
	"Discussion Reply": "lms.lms.discussions.threads.LMSDiscussionReply",
}

extend_doctype_class = {"File": ["lms.lms.access.files.RestrictedFile"]}

# Document Events
# ---------------
# Hook on document methods and events

CHILD_ROW_MOVE_GATE = "lms.lms.access.authored.refuse_moved_child_rows"

# Child rows whose parent's `validate` holds their rules.
CHILD_ROWS = (
	"Batch Course",
	"Course Instructor",
	"LMS Assessment",
	"LMS Batch Timetable",
	"LMS Content Author",
	"LMS Coupon Item",
	"LMS Course Source",
	"LMS Lesson Assessment",
	"LMS Price",
	"LMS Program Course",
	"LMS Program Member",
	"LMS Quiz Question",
	"LMS Quiz Result",
	"LMS Role Assignment",
	"LMS Test Case",
	"LMS Test Case Submission",
	"LMS Timetable Legend",
	"Related Courses",
)
CHILD_ROW_GATE = "lms.lms.access.authored.refuse_row_saved_without_its_parent"

doc_events = {
	**{doctype: {"validate": CHILD_ROW_GATE, "on_trash": CHILD_ROW_GATE} for doctype in CHILD_ROWS},
	"*": {
		"on_change": [
			"lms.lms.doctype.lms_badge.lms_badge.process_badges",
			"lms.lms.flow.publish_flow_change",
		],
		"on_trash": "lms.lms.flow.publish_flow_change",
	},
	# A row may not be taken out of a parent the user can't write: update_child_table
	# saves every submitted row by name with no ownership check.
	"LMS Quiz": {"validate": CHILD_ROW_MOVE_GATE, "after_insert": "lms.lms.telemetry.quiz_created"},
	"LMS Programming Exercise": {"validate": CHILD_ROW_MOVE_GATE},
	"LMS Assignment": {
		"validate": CHILD_ROW_MOVE_GATE,
		"after_insert": "lms.lms.telemetry.assignment_created",
	},
	"LMS Question": {"validate": CHILD_ROW_MOVE_GATE},
	"LMS Program": {"validate": CHILD_ROW_MOVE_GATE},
	"File": {
		"before_validate": [
			"lms.lms.learner_access.refuse_learner_active_content",
			"lms.lms.learner_access.keep_learner_upload_private",
		]
	},
	"ToDo": {"validate": "lms.lms.learner_access.refuse_learner_assignment"},
	"Integration Request": {"validate": "lms.lms.payments.callbacks.keep_requested_charge"},
	"DocShare": {
		"validate": [
			"lms.lms.learner_access.refuse_learner_share",
			"lms.lms.access.sharing.refuse_share_past_people",
		]
	},
	"Comment": {"validate": "lms.lms.learner_access.refuse_learner_mention"},
	"User": {
		"validate": ["lms.lms.users.signup.set_username", "lms.lms.files.publish_profile_images"],
		"before_insert": "lms.lms.users.signup.add_lms_student_role",
		"on_update": [
			"lms.lms.access.sharing.unshare_from_former_staff",
			"lms.lms.users.signup.update_username_copies",
			"lms.lms.users.signup.update_copied_names",
			"lms.lms.doctype.evaluator_schedule.evaluator_schedule.sync_evaluator_schedule",
		],
		"on_trash": "lms.lms.doctype.evaluator_schedule.evaluator_schedule.delete_evaluator_schedule",
	},
	# Product events for Pulse: one per step a site takes (see lms.lms.telemetry).
	"LMS Course": {
		"validate": CHILD_ROW_MOVE_GATE,
		"before_rename": "lms.lms.utils.refuse_shared_name",
		"on_update": "lms.lms.telemetry.course_saved",
	},
	"Course Chapter": {"validate": CHILD_ROW_MOVE_GATE, "after_insert": "lms.lms.telemetry.chapter_created"},
	# A course built with AI from another course reads each lesson edit, so Lumi never teaches a stale copy.
	"Course Lesson": {
		"after_insert": "lms.lms.telemetry.lesson_created",
		"on_update": "lms.lms.ai.course_material.lesson_changed",
		"on_trash": "lms.lms.ai.course_material.lesson_changed",
	},
	"Google Calendar": {"validate": "lms.lms.evaluations.google_calendar.refuse_calendar_for_staff"},
	"LMS Batch": {
		"validate": CHILD_ROW_MOVE_GATE,
		"before_rename": "lms.lms.utils.refuse_shared_name",
		"on_update": "lms.lms.telemetry.batch_saved",
	},
	"LMS Live Class": {"after_insert": "lms.lms.telemetry.live_class_created"},
	# An AI course's score and pass date follow the learner's progress and quiz results.
	"LMS Enrollment": {
		"after_insert": "lms.lms.telemetry.enrolled_in_course",
		"on_update": "lms.lms.ai.course_learning.learner_activity",
	},
	"LMS Quiz Submission": {"after_insert": "lms.lms.ai.course_learning.learner_activity"},
	"LMS Batch Enrollment": {"after_insert": "lms.lms.telemetry.enrolled_in_batch"},
	"LMS Certificate": {"after_insert": "lms.lms.telemetry.certificate_issued"},
	"LMS Settings": {"on_update": "lms.lms.telemetry.payment_gateway_saved"},
}

# Scheduled Tasks
# ---------------
scheduler_events = {
	"all": [
		"lms.lms.live_classes.invites.retry_pending_invites",
	],
	"hourly": [
		"lms.lms.evaluations.jobs.schedule_evals",
		"lms.lms.evaluations.jobs.mark_past_evals_awaiting_result",
		"lms.lms.live_classes.attendance.update_attendance",
		"lms.lms.day1_email.send_day1_email",
		"lms.lms.ai.voice.keep_pass_fresh",
	],
	"daily": [
		"lms.lms.scorm.package.remove_superseded",
		"lms.lms.uploads.remove_unfinished_uploads",
		"lms.lms.ai.about_learner.forget_expired",
		"lms.job.doctype.job_opportunity.job_opportunity.update_job_openings",
		"lms.lms.doctype.lms_payment.lms_payment.send_payment_reminder",
		"lms.lms.batches.notifications.send_batch_start_reminder",
		"lms.lms.batches.notifications.send_evaluation_deadline_reminder",
		"lms.lms.live_classes.reminders.send_live_class_reminder",
		"lms.lms.lessons.titles.rename_settled_untitled_lessons",
		"lms.lms.evaluations.jobs.clear_expired_time_off",
	],
}


# Frappe v17 refuses learners, who are Website Users, every method without `@allow_learners`.
enforce_website_user_check = True

# Overriding Methods
# ------------------------------
override_whitelisted_methods = {
	# One sign-up, so Frappe's keeps to the same limits, reply and log. The test module that
	# imports it is importable as a method too.
	"frappe.core.doctype.user.user.sign_up": "lms.lms.users.signup.sign_up",
	"frappe.core.doctype.user.test_user.sign_up": "lms.lms.users.signup.sign_up",
	"frappe.desk.search.get_names_for_mentions": "lms.lms.learner_access.get_names_for_mentions",
	# A read has no document to guard, and an override matches the exact path: the test modules
	# that import these functions are importable as methods too.
	"frappe.tests.test_search.get_names_for_mentions": "lms.lms.learner_access.get_names_for_mentions",
	# Both return any user's email and full name; Frappe v16 answers learners too.
	"frappe.desk.form.load.get_user_info_for_viewers": "lms.lms.learner_access.get_user_info_for_viewers",
	"frappe.email.get_recipient_avatars": "lms.lms.learner_access.get_recipient_avatars",
	"frappe.contacts.doctype.contact.test_contact.get_recipient_avatars": "lms.lms.learner_access.get_recipient_avatars",
	"frappe.realtime.has_permission": "lms.lms.discussions.threads.can_join_room",
	# Every Google Calendar sign-in, Slots tab or Desk, carries a `state` the callback checks.
	"frappe.integrations.doctype.google_calendar.google_calendar.authorize_access": "lms.lms.evaluations.google_sign_in.authorize_google_calendar_access",
	"frappe.integrations.doctype.google_calendar.google_calendar.google_callback": "lms.lms.evaluations.google_sign_in.google_calendar_callback",
	# The framework's setup password step saves through this, which also asks on Frappe Cloud v2
	# and sites with email login links; drop it once the framework's own check does.
	"frappe.core.doctype.user.user.set_first_password": "lms.lms.onboarding.set_first_password",
}

# Add all simple route rules here
website_route_rules = [
	{"from_route": f"/{get_lms_path()}/<path:app_path>", "to_route": "_lms"},
	{"from_route": f"/{get_lms_path()}", "to_route": "_lms"},
	{
		"from_route": "/courses/<course_name>/<certificate_id>",
		"to_route": "certificate",
	},
]

website_redirects = [
	{"source": "/update-profile", "target": "/edit-profile"},
	{"source": "/courses", "target": f"/{get_lms_path()}/courses"},
	{
		"source": r"^/courses/.*$",
		"target": f"/{get_lms_path()}/courses",
	},
	{"source": "/batches", "target": f"/{get_lms_path()}/batches"},
	{
		"source": r"/batches/(.*)",
		"target": f"/{get_lms_path()}/batches",
		"match_with_query_string": True,
	},
	{"source": "/job-openings", "target": f"/{get_lms_path()}/job-openings"},
	{
		"source": r"/job-openings/(.*)",
		"target": f"/{get_lms_path()}/job-openings",
		"match_with_query_string": True,
	},
	{"source": "/statistics", "target": f"/{get_lms_path()}/statistics"},
	{"source": "_lms", "target": f"/{get_lms_path()}"},
]

jinja = {
	"methods": [
		"lms.lms.utils.get_lms_route",
	],
	"filters": [],
}

extend_bootinfo = [
	"lms.lms.utils.extend_bootinfo",
]

has_website_permission = {
	"LMS Certificate Evaluation": "lms.lms.doctype.lms_certificate_evaluation.lms_certificate_evaluation.has_website_permission",
	"LMS Certificate": "lms.lms.doctype.lms_certificate.lms_certificate.has_website_permission",
}

## Markdown Macros for Lessons
lms_markdown_macro_renderers = {
	"YouTubeVideo": "lms.plugins.youtube_video_renderer",
	"Video": "lms.plugins.video_renderer",
	"Embed": "lms.plugins.embed_renderer",
	"Audio": "lms.plugins.audio_renderer",
	"PDF": "lms.plugins.pdf_renderer",
}

page_renderer = [
	"lms.page_renderers.SCORMRenderer",
]

signup_form_template = "lms.plugins.show_custom_signup"

on_login = "lms.lms.users.signup.on_login"

get_site_info = "lms.activation.get_site_info"

add_to_apps_screen = [
	{
		"name": "lms",
		"logo": "/assets/lms/frontend/learning.svg",
		"title": "Learning",
		"route": f"/{get_lms_path()}",
		"has_permission": "lms.lms.api.check_app_permission",
	}
]

sqlite_search = ["lms.sqlite.LearningSearch"]
require_type_annotated_api_methods = True
export_python_type_annotations = True

# === Raven membership provider ===
# Hook contract + admin setup: ../raven-membership-provider.md
# TODO: that page is an interim capture. Publish it at docs.frappe.io/learning
# (specs/extensibility.md: "A hook isn't shipped until the docs exist") and delete it.
# LMS contributes its rule types + evaluator to the standalone `raven_integration`
# app via the `raven_membership_providers` hook. See lms/raven_provider.py.
raven_membership_providers = ["lms.raven_provider.get_provider"]

# Settings > Integrations > Raven sits inside the Settings modal, which is open to
# any Moderator, so the endpoints behind it have to be too. raven_integration gates
# on System Manager plus whatever this hook names, and grants the named roles the
# permissions its own doctypes need on install/migrate.
raven_integration_manager_roles = ["Moderator"]

# The sidebar's built-in rows, in default order. The row says where it sits and whether it
# shows; the JavaScript entry of the same name1 says what it is.
standard_sidebar_items = [
	{"name1": "home", "is_standard": 1, "item_type": "Built-in"},
	{"name1": "search", "is_standard": 1, "item_type": "Built-in"},
	{"name1": "notifications", "is_standard": 1, "item_type": "Built-in"},
	{"name1": "courses", "is_standard": 1, "item_type": "Built-in"},
	{"name1": "programs", "is_standard": 1, "item_type": "Built-in"},
	{"name1": "batches", "is_standard": 1, "item_type": "Built-in"},
	{"name1": "certifications", "is_standard": 1, "item_type": "Built-in"},
	{"name1": "jobs", "is_standard": 1, "item_type": "Built-in"},
	{"name1": "statistics", "is_standard": 1, "item_type": "Built-in"},
	{"name1": "contact_us", "is_standard": 1, "item_type": "Built-in"},
	{"name1": "quizzes", "is_standard": 1, "item_type": "Built-in"},
	{"name1": "assignments", "is_standard": 1, "item_type": "Built-in"},
	{"name1": "programming_exercises", "is_standard": 1, "item_type": "Built-in"},
]

# Kept when the site cache is cleared, as renaming a course does: a learner's place in a lesson
# or role-play, material being read, what Flow drafted or found, and where a renamed course went.
persistent_cache_keys = [
	"lms:*",
	"lms_reading_*",
	"lms_course_reading:*",
	"lms_course_outcome:*",
	"lms_check_rewritten:*",
	"lms_course_found_material:*",
]
