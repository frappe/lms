import frappe

from . import __version__ as app_version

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


def get_lms_path():
	"""Bench-wide: read once at import. Set lms_path in common_site_config.json."""
	path = "lms"
	if frappe.conf and frappe.conf.get("lms_path"):
		path = frappe.conf.get("lms_path")
	return path.strip("/")


# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/lms/css/lms.css"
# app_include_js = "/assets/lms/js/lms.js"

# include js, css files in header of web template
# web_include_css = "/assets/lms/css/lms.css"
web_include_js = []

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "lms/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Installation
# ------------

# before_install = "lms.install.before_install"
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
	# Also on migrate, not only after_sync. Both seeders are create-if-absent, and
	# running the sidebar one on fresh installs alone means a fourteenth built-in
	# added to `standard_sidebar_items` later never reaches a site that has
	# already run the v2_0 patch -- which is what its own docstring promises.
	"lms.lms.sidebar.seed_sidebar_items",
	"lms.lms.docperm_shadow.warn_about_shadowed_permlevels",
	# Also on migrate: a site that already has Learning gets the client from an update, and a
	# changed `mcp_gateway_url` is picked up. It returns early when the client is current.
	"lms.lms.connector.ensure_gateway_client",
	"lms.lms.discussion.add_discussion_indexes",
	# Site backups keep a package's ZIP, not its extracted folder; a restore rebuilds it.
	"lms.lms.scorm.package.rebuild_missing",
]

# /files/ never reaches the page renderers, so the old /files/scorm/ package URLs redirect here.
before_request = ["lms.lms.scorm.serve.redirect_old_file_urls"]

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "lms.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# User Link searches match the full name or username unless the user may read User.
standard_queries = {
	"User": "lms.lms.user.user_query",
	"LMS Source": "lms.lms.doctype.lms_source.lms_source.search_sources",
}

permission_query_conditions = {
	"User": "lms.lms.learner_access.get_user_query_conditions",
	"Notification Log": "lms.lms.learner_access.get_hidden_query_conditions",
	"User Group": "lms.lms.learner_access.get_hidden_query_conditions",
	"Discussion Topic": "lms.lms.discussion.get_topic_query_conditions",
	"Discussion Reply": "lms.lms.discussion.get_reply_query_conditions",
	"LMS Course": "lms.lms.doctype.lms_course.lms_course.get_permission_query_conditions",
	"Course Chapter": "lms.lms.doctype.course_chapter.course_chapter.get_permission_query_conditions",
	"LMS SCORM Package": "lms.lms.doctype.lms_scorm_package.lms_scorm_package.get_permission_query_conditions",
	"LMS Course Progress": "lms.lms.doctype.lms_course_progress.lms_course_progress.get_permission_query_conditions",
	"LMS Video Watch Duration": "lms.lms.doctype.lms_video_watch_duration.lms_video_watch_duration.get_permission_query_conditions",
	"LMS Course Review": "lms.lms.doctype.lms_course_review.lms_course_review.get_permission_query_conditions",
	"LMS Enrollment": "lms.lms.doctype.lms_enrollment.lms_enrollment.get_permission_query_conditions",
	"LMS Coupon": "lms.lms.doctype.lms_coupon.lms_coupon.get_permission_query_conditions",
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
	"*": "lms.lms.learner_access.has_permission",
	"Discussion Topic": "lms.lms.discussion.has_permission",
	"Discussion Reply": "lms.lms.discussion.has_permission",
	"LMS Course": "lms.lms.doctype.lms_course.lms_course.has_permission",
	"Course Chapter": "lms.lms.doctype.course_chapter.course_chapter.has_permission",
	"LMS SCORM Package": "lms.lms.doctype.lms_scorm_package.lms_scorm_package.has_permission",
	"LMS Course Progress": "lms.lms.doctype.lms_course_progress.lms_course_progress.has_permission",
	"LMS Video Watch Duration": "lms.lms.doctype.lms_video_watch_duration.lms_video_watch_duration.has_permission",
	"LMS Course Review": "lms.lms.doctype.lms_course_review.lms_course_review.has_permission",
	"LMS Enrollment": "lms.lms.doctype.lms_enrollment.lms_enrollment.has_permission",
	"LMS Coupon": "lms.lms.doctype.lms_coupon.lms_coupon.has_permission",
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

# nosemgrep: override-doctype-class - each extends the frappe class: Web Template adds LMS widgets to its context, Discussion Topic keeps its reference fixed, Discussion Reply sanitises its HTML
override_doctype_class = {
	"Web Template": "lms.overrides.web_template.CustomWebTemplate",
	"Discussion Topic": "lms.lms.discussion.LMSDiscussionTopic",
	"Discussion Reply": "lms.lms.discussion.LMSDiscussionReply",
}

# Document Events
# ---------------
# Hook on document methods and events

CHILD_ROW_MOVE_GATE = "lms.lms.access.authored.refuse_moving_child_rows_out_of_content_the_user_cannot_write"

doc_events = {
	"*": {
		"on_change": [
			"lms.lms.doctype.lms_badge.lms_badge.process_badges",
			"lms.lms.flow.publish_flow_change",
		],
		"on_trash": "lms.lms.flow.publish_flow_change",
	},
	# One rule, two entry points: a child row whose stored parent is not the one it is
	# being saved under answers to the parent it is leaving.
	#
	# On the child, because has_child_permission is only ever shown the parent named on
	# the row being saved, so a row moved out of somebody else's quiz is checked against
	# the destination alone. A has_permission entry for a child would never be called --
	# frappe.has_permission returns has_child_permission for an istable doctype before
	# any controller hook for the child is reached.
	#
	# On the parent, because doc_events on a child do NOT fire when its parent saves its
	# own children, and Document.update_child_table db_updates every submitted row by
	# name with no ownership check. A save of the thief's own quiz naming a foreign row
	# is checked for `write` on the destination only, and reaches the child gate never.
	"LMS Quiz": {"validate": CHILD_ROW_MOVE_GATE, "after_insert": "lms.lms.telemetry.quiz_created"},
	"LMS Programming Exercise": {"validate": CHILD_ROW_MOVE_GATE},
	"LMS Assignment": {
		"validate": CHILD_ROW_MOVE_GATE,
		"after_insert": "lms.lms.telemetry.assignment_created",
	},
	"LMS Question": {"validate": CHILD_ROW_MOVE_GATE},
	"LMS Quiz Question": {"validate": CHILD_ROW_MOVE_GATE},
	"LMS Test Case": {"validate": CHILD_ROW_MOVE_GATE},
	"LMS Content Author": {"validate": CHILD_ROW_MOVE_GATE},
	# LMS Program carries `authors` too -- composed into its own has_permission hook
	# rather than registered on the shared gate -- so the same two doors reach its
	# child tables.
	"LMS Program": {"validate": CHILD_ROW_MOVE_GATE},
	"LMS Program Course": {"validate": CHILD_ROW_MOVE_GATE},
	"LMS Program Member": {"validate": CHILD_ROW_MOVE_GATE},
	"User": {
		"validate": "lms.lms.user.set_username",
		"before_insert": [
			"lms.lms.user.add_lms_student_role",
			"lms.lms.learner_access.set_learner_defaults",
		],
		"after_insert": "lms.lms.learner_access.turn_off_event_digest",
		"on_update": [
			"lms.lms.access.sharing.unshare_from_former_staff",
			"lms.lms.doctype.evaluator_schedule.evaluator_schedule.sync_evaluator_schedule",
		],
		"on_trash": "lms.lms.doctype.evaluator_schedule.evaluator_schedule.delete_evaluator_schedule",
	},
	# Product events for Pulse: one per step a site takes (see lms.lms.telemetry).
	"LMS Course": {"validate": CHILD_ROW_MOVE_GATE, "on_update": "lms.lms.telemetry.course_saved"},
	"Course Chapter": {"validate": CHILD_ROW_MOVE_GATE, "after_insert": "lms.lms.telemetry.chapter_created"},
	# A course built with AI from another course reads each lesson edit, so Lumi never teaches a stale copy.
	"Course Lesson": {
		"after_insert": "lms.lms.telemetry.lesson_created",
		"on_update": "lms.lms.ai.course_material.lesson_changed",
		"on_trash": "lms.lms.ai.course_material.lesson_changed",
	},
	"LMS Batch": {"validate": CHILD_ROW_MOVE_GATE, "on_update": "lms.lms.telemetry.batch_saved"},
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
		"lms.lms.doctype.lms_live_class.lms_live_class.retry_pending_invites",
	],
	"hourly": [
		"lms.lms.doctype.lms_certificate_request.lms_certificate_request.schedule_evals",
		"lms.lms.doctype.lms_certificate_request.lms_certificate_request.mark_past_evals_awaiting_result",
		"lms.lms.doctype.lms_live_class.lms_live_class.update_attendance",
		"lms.lms.day1_email.send_day1_email",
	],
	"daily": [
		"lms.lms.scorm.package.remove_superseded",
		"lms.job.doctype.job_opportunity.job_opportunity.update_job_openings",
		"lms.lms.doctype.lms_payment.lms_payment.send_payment_reminder",
		"lms.lms.batch_notifications.send_batch_start_reminder",
		"lms.lms.doctype.lms_live_class.lms_live_class.send_live_class_reminder",
		"lms.lms.doctype.course_lesson.course_lesson.rename_settled_untitled_lessons",
		"lms.lms.doctype.evaluator_schedule.evaluator_schedule.clear_expired_time_off",
	],
}

# Testing
# -------

# before_tests = "lms.install.before_tests"

# Overriding Methods
# ------------------------------
#
override_whitelisted_methods = {
	"frappe.desk.search.get_names_for_mentions": "lms.lms.learner_access.get_names_for_mentions",
	"frappe.core.doctype.communication.email.make": "lms.lms.learner_access.make_communication",
	"frappe.realtime.has_permission": "lms.lms.discussion.can_join_room",
	# Every Google Calendar sign-in, Slots tab or Desk, carries a `state` the callback checks.
	"frappe.integrations.doctype.google_calendar.google_calendar.authorize_access": "lms.lms.evaluator_calendar.authorize_google_calendar_access",
	"frappe.integrations.doctype.google_calendar.google_calendar.google_callback": "lms.lms.evaluator_calendar.google_calendar_callback",
	# The framework's setup password step saves through this, which also asks on Frappe Cloud v2
	# and sites with email login links; drop it once the framework's own check does.
	"frappe.core.doctype.user.user.set_first_password": "lms.lms.onboarding.set_first_password",
}
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "lms.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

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

update_website_context = [
	"lms.widgets.update_website_context",
]

jinja = {
	"methods": [
		"lms.lms.lessons.get_lesson_count",
		"lms.lms.utils.get_instructors",
		"lms.lms.lessons.get_lesson_index",
		"lms.lms.lessons.get_lesson_url",
		"lms.lms.utils.get_lms_route",
		"lms.lms.utils.is_instructor",
		"lms.lms.utils.get_palette",
	],
	"filters": [],
}

extend_bootinfo = [
	"lms.lms.utils.extend_bootinfo",
]
## Specify the additional tabs to be included in the user profile page.
## Each entry must be a subclass of lms.lms.plugins.ProfileTab
# profile_tabs = []

## Specify the extension to be used to control what scripts and stylesheets
## to be included in lesson pages. The specified value must be be a
## subclass of lms.plugins.PageExtension
# lms_lesson_page_extension = None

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

# set this to "/" to have profiles on the top-level
profile_url_prefix = "/users/"

signup_form_template = "lms.plugins.show_custom_signup"

on_login = "lms.lms.user.on_login"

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

# The sidebar's built-in rows, and their default order — which reproduces what
# getSidebarItems() renders today, exactly. An app that wants a fourteenth adds
# it here; the row says where it sits and whether it shows, and the JavaScript
# entry of the same name1 says what it is.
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
