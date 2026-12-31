"""API methods for the LMS."""

import hashlib
import io
import json
import os
import re
import shutil
import stat
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from xml.dom.minidom import parseString

import frappe
from frappe import _
from frappe.email.email_body import get_message_id
from frappe.integrations.frappe_providers.frappecloud_billing import (
	current_site_info,
	is_fc_site,
)
from frappe.query_builder.functions import Cast_
from frappe.rate_limiter import rate_limit
from frappe.translate import get_all_translations, get_user_lang
from frappe.utils import (
	add_days,
	cint,
	cstr,
	date_diff,
	flt,
	format_date,
	get_datetime,
	get_fullname,
	get_string_between,
	get_system_timezone,
	get_time,
	getdate,
	now,
	strip_html,
)
from frappe.utils.password import get_decrypted_password, remove_encrypted_password
from frappe.utils.response import Response
from pypika import functions as fn

from lms.lms.bulk_enrollment import (
	can_enroll_others,
	can_record_payments,
	enroll_each,
	get_paid_kind,
	get_preview,
	parse_members,
	parse_payment_args,
	require_enroll_target,
	require_user,
	resolve_payment,
	search_users,
)
from lms.lms.code_runner import code_to_store, refuse_paused_runs, run_test_cases
from lms.lms.course_import_export import (
	export_course_zip,
	get_uploaded_zip_path,
	import_course_zip,
	validate_archive,
)
from lms.lms.doctype.course_lesson.course_lesson import save_progress
from lms.lms.doctype.lms_batch.lms_batch import is_enrollment_open
from lms.lms.doctype.lms_certificate.lms_certificate import evaluates_certificate, get_latest_certificate
from lms.lms.doctype.lms_certificate_evaluation.lms_certificate_evaluation import can_evaluate
from lms.lms.doctype.lms_video_watch_duration.lms_video_watch_duration import (
	MAX_VIDEOS,
	get_lesson_text,
	is_in_lesson,
)
from lms.lms.embeds import get_embed_config
from lms.lms.html_sanitizer import sanitize_rich_text
from lms.lms.people import forget_evaluator, is_grader
from lms.lms.permissions import (
	ASSESSMENT_DOCTYPES,
	can_administer_assessment,
	can_author_assessment,
	can_author_batch,
	can_author_course,
	can_instruct_batch,
	is_site_administrator,
	resolve_lesson_course,
	stored_authors,
)
from lms.lms.pricing import get_primary_currency
from lms.lms.sidebar import LEGACY_VISIBILITY_FIELDS, ROW_FIELDS, get_sidebar_rows
from lms.lms.student_view import batch_learners
from lms.lms.telemetry import demo_batch
from lms.lms.uploads import get_upload_content
from lms.lms.user_emails import (
	get_email_address,
	get_email_addresses,
	get_mail_sender,
	get_user_by_email,
	get_user_display_id,
)
from lms.lms.utils import (
	LMS_ROLES,
	_latest_exercise_submissions,
	attach_file_to_doc,
	can_access_topic,
	can_view_billing_item,
	check_filter_value,
	format_timezone,
	get_attachable_file,
	get_batch_details,
	get_course_details,
	get_editorjs_blocks,
	get_evaluator,
	get_field_meta,
	get_instructors,
	get_lms_route,
	guest_access_allowed,
	guest_access_required,
	has_course_instructor_role,
	has_evaluator_role,
	has_lms_role,
	has_message,
	has_moderator_role,
	hide_user_emails,
	prepare_inline_images,
	read_file_bytes,
	resolve_page_length,
	resolve_user,
)


@frappe.whitelist(methods=["POST"])
def hide_profile_nudge():
	"""Stop showing the "Complete your profile" card to the caller."""
	if frappe.session.user == "Guest":
		return
	frappe.defaults.set_user_default("lms_hide_profile_nudge", 1)


@frappe.whitelist()
def get_user_info():
	if frappe.session.user == "Guest":
		return None

	user = frappe.db.get_value(
		"User",
		frappe.session.user,
		[
			"name",
			"email",
			"enabled",
			"user_image",
			"full_name",
			"user_type",
			"username",
			"bio",
			"headline",
			"last_login",
		],
		as_dict=1,
	)
	user["roles"] = frappe.get_roles(user.name)
	user.hide_profile_nudge = cint(frappe.defaults.get_user_default("lms_hide_profile_nudge"))
	user.is_instructor = "Course Creator" in user.roles
	user.is_moderator = "Moderator" in user.roles
	user.is_evaluator = "Batch Evaluator" in user.roles
	user.is_student = not user.is_instructor and not user.is_moderator and not user.is_evaluator
	user.is_fc_site = is_fc_site()
	user.is_system_manager = "System Manager" in user.roles
	# Someone signed in without an LMS role is treated as a guest.
	user.has_lms_role = has_lms_role() or user.is_system_manager
	user.sitename = frappe.local.site
	user.developer_mode = frappe.conf.developer_mode
	if user.is_fc_site and user.is_system_manager:
		user.site_info = current_site_info()
	user.cloud_settings = get_cloud_settings_context()
	user.permissions = _doctype_permissions()
	user.can_use_flow = can_use_flow()
	return user


def get_cloud_settings_context() -> dict:
	try:
		from frappe.integrations.frappe_providers.cloud_settings import get_boot_context
	except ImportError:
		# Frappe without Cloud Settings is older than any Frappe Cloud v2 site.
		return {"enabled": False}
	return get_boot_context()


def can_use_flow() -> bool:
	"""Matches the check Frappe's Flow launcher makes before adding its panel to the page."""
	return bool(frappe.db.exists("DocType", "Flow Session")) and frappe.has_permission("Flow Session", "read")


PERMISSION_DOCTYPES = (
	"LMS Course",
	"Course Chapter",
	"Course Lesson",
	"LMS Batch",
	"LMS Quiz",
	"LMS Assignment",
	"LMS Program",
	"Job Opportunity",
	"LMS Course Review",
	"LMS Lesson Note",
	"Discussion Topic",
	"Discussion Reply",
)


MAX_PERMISSION_BATCH = 200


@frappe.whitelist()
def get_doc_permissions_many(doctype: str, names: str | list[str]):
	"""Evaluated permissions for several documents of one doctype.

	Batched because a course outline resolves affordances for every lesson on
	screen at once; one call per document behind a hide-until-known gate is one
	flicker per document. CRM asks per document (crm/frontend/src/data/
	document.js) because its form view opens one.

	doctype/names are annotated rather than isinstance-checked because
	require_type_annotated_api_methods is on (hooks.py), so frappe rejects a
	wrong type before this body runs — in a request and in tests alike."""
	if isinstance(names, str):
		names = frappe.parse_json(names)

	if not isinstance(names, list):
		frappe.throw(_("names must be a list"))

	if len(names) > MAX_PERMISSION_BATCH:
		frappe.throw(_("At most {0} documents per request").format(MAX_PERMISSION_BATCH))

	if not frappe.db.exists("DocType", doctype):
		frappe.throw(_("Unknown doctype"))

	out = {}
	for name in names:
		if not isinstance(name, str):
			continue
		try:
			doc = frappe.get_lazy_doc(doctype, name)
		except frappe.DoesNotExistError:
			out[name] = {}
			continue
		perms = frappe.permissions.get_doc_permissions(doc)
		# A document the caller cannot read answers exactly like one that does not
		# exist. Anything else lets a caller submit guessed names and read the
		# difference: a permission map means the row is real, {} means it is not.
		# The UI needs no more than this — hide-until-known treats a missing ptype
		# as a deny, so {} and read=0 render the same.
		out[name] = perms if perms.get("read") else {}
	return out


def _doctype_permissions():
	"""Doctype-level answers for surfaces that have no docname yet: nav items and
	route guards. Document-level answers come from get_doc_permissions_many."""
	out = {}
	for doctype in PERMISSION_DOCTYPES:
		out[doctype] = {
			ptype: 1 if frappe.has_permission(doctype, ptype) else 0
			for ptype in ("read", "write", "create", "delete")
		}
	return out


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - returns only the UI's translation catalogue, which guests have always been served
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
def get_translations():
	# The user's language, else the system's, as Desk resolves it.
	return get_all_translations(get_user_lang())


@frappe.whitelist()
def validate_billing_access(billing_type: str, name: str):
	doctype = "LMS Batch" if billing_type == "batch" else "LMS Course"
	access, message = verify_billing_access(doctype, name, billing_type)

	address = frappe.db.get_value(
		"Address",
		{"email_id": get_email_address()},
		[
			"name",
			"address_title as billing_name",
			"address_line1",
			"address_line2",
			"city",
			"state",
			"country",
			"pincode",
			"phone",
		],
		as_dict=1,
	)

	payment_fields = get_payment_field_meta()
	address_fields = get_field_meta(
		"Address",
		[
			"address_line1",
			"address_line2",
			"city",
			"state",
			"country",
			"pincode",
			"phone",
		],
	)
	billing_field_meta = {**payment_fields, **address_fields}

	return {
		"access": access,
		"message": message,
		"address": address,
		"billing_field_meta": billing_field_meta,
	}


@frappe.whitelist()
def get_payment_field_meta():
	return get_field_meta(
		"LMS Payment",
		[
			"member",
			"billing_name",
			"source",
			"payment_for_document_type",
			"payment_for_document",
			"currency",
			"amount",
			"amount_with_gst",
			"original_amount",
			"discount_amount",
			"coupon",
			"coupon_code",
			"address",
			"gstin",
			"pan",
			"payment_id",
			"order_id",
			"member_consent",
		],
	)


def verify_billing_access(doctype, name, billing_type):
	access = True
	message = ""

	if frappe.session.user == "Guest":
		access = False
		message = _("Please login to continue with payment.")

	if access and billing_type not in ["course", "batch", "certificate"]:
		access = False
		message = _("Module is incorrect.")

	if access and not can_view_billing_item(doctype, name):
		access = False
		message = _("Module Name is incorrect or does not exist.")

	if access and billing_type == "course":
		membership = frappe.db.exists("LMS Enrollment", {"member": frappe.session.user, "course": name})
		if membership:
			access = False
			message = _("You are already enrolled for this course.")

	elif access and billing_type == "batch":
		membership = frappe.db.exists("LMS Batch Enrollment", {"member": frappe.session.user, "batch": name})
		if membership:
			access = False
			message = _("You are already enrolled for this batch.")

		seat_count = cint(frappe.get_cached_value("LMS Batch", name, "seat_count"))
		number_of_students = frappe.db.count("LMS Batch Enrollment", batch_learners(name))
		# No seat count means no limit.
		if seat_count and seat_count <= number_of_students:
			access = False
			message = _("Batch is sold out.")

		if not is_enrollment_open(name):
			access = False
			message = _("Enrollment for this batch is closed.")

	elif access and billing_type == "certificate":
		purchased_certificate = frappe.db.exists(
			"LMS Enrollment",
			{
				"course": name,
				"member": frappe.session.user,
				"purchased_certificate": 1,
			},
		)
		if purchased_certificate:
			access = False
			message = _("You have already purchased the certificate for this course.")

	return access, message


# nosemgrep: security.guest-whitelisted-method - pre-existing grant, unchanged by this branch; guests see only open job posts. Flagged only because semgrep ci re-scans the whole function when its body changes.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
def get_job_details(job: str):
	if not isinstance(job, str):
		frappe.throw(_("Job must be a string."))

	job_details = frappe.db.get_value(
		"Job Opportunity",
		job,
		[
			"job_title",
			"location",
			"country",
			"type",
			"work_mode",
			"company_name",
			"company_logo",
			"company_website",
			"name",
			"creation",
			"description",
			"owner",
			"status",
		],
		as_dict=1,
	)
	if not job_details or not can_see_job(job_details.pop("status"), job_details.owner):
		return None

	job_details.applicants = frappe.db.count("LMS Job Application", {"job": job})
	hide_user_emails([job_details], "owner")

	return job_details


# nosemgrep: guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
def get_own_assignment_submission(assignment: str):
	"""Name of the current user's submission for an assignment, if any.

	Mirrors the uniqueness rule enforced in LMS Assignment Submission.validate_duplicates,
	which keys on `member`. A permission-filtered lookup (frappe.client.get_value) keys on
	`owner` for students, so a submission created on the student's behalf reads back as
	absent and the client tries to insert a duplicate.

	Guest-allowed because the read-only assignment view renders on public lessons; a guest
	owns no submission, so this returns None and the client routes to a new submission.
	"""
	if not isinstance(assignment, str):
		frappe.throw(_("Assignment must be a string."))

	return frappe.db.get_value(
		"LMS Assignment Submission",
		{"assignment": assignment, "member": frappe.session.user},
		"name",
	)


@frappe.whitelist(methods=["GET", "POST"])
def get_job_applications(
	filters: dict, start: int = 0, limit_start: int | None = None, limit_page_length: int | None = None
) -> list[dict]:
	"""Applications to a job the caller posted, newest first, with the applicants by name and
	username. `filters` take the job and a search on those two."""
	if limit_start is not None:
		start = limit_start
	application, user, query = get_job_application_query(filters)
	return (
		query.select(
			application.name,
			application.creation,
			application.resume,
			user.username,
			user.full_name,
			user.user_image,
		)
		.orderby(application.creation, order=frappe.qb.desc)
		.orderby(application.name)
		.offset(max(cint(start), 0))
		.limit(resolve_page_length(limit_page_length))
		.run(as_dict=True)
	)


@frappe.whitelist(methods=["GET", "POST"])
def get_job_applications_count(filters: dict) -> int:
	"""How many applications get_job_applications lists for the same filters."""
	_application, _user, query = get_job_application_query(filters)
	return query.select(fn.Count("*")).run()[0][0]


def get_job_application_query(filters: dict):
	job, search = filters.get("job"), filters.get("search")
	check_posted_job(job)
	application = frappe.qb.DocType("LMS Job Application")
	user = frappe.qb.DocType("User")
	query = (
		frappe.qb.from_(application)
		.join(user)
		.on(user.name == application.user)
		.where(application.job == job)
	)
	if search:
		query = query.where(user.full_name.like(f"%{search}%") | user.username.like(f"%{search}%"))
	return application, user, query


@frappe.whitelist(methods=["GET"])
def download_resume(application: str) -> None:
	"""Send the job's poster an applicant's resume, a file only the applicant may read."""
	doc = frappe.get_doc("LMS Job Application", application)
	check_posted_job(doc.job)
	resume = get_attachable_file(doc.resume, doc, doc.user)
	if not resume:
		frappe.throw(_("The resume could not be found."), frappe.DoesNotExistError)
	resume_file = frappe.get_doc("File", resume.name)
	frappe.local.response.update(
		{"type": "download", "filename": resume_file.file_name, "filecontent": read_file_bytes(resume_file)}
	)


def check_posted_job(job: str) -> None:
	if not isinstance(job, str) or not posted_job(job):
		frappe.throw(_("Only the job's poster can read its applications."), frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=60 * 60, user_based=True)
def send_job_application_email(application: str, subject: str, message: str):
	"""Email an applicant as the job's poster or a Moderator. The address is looked up here,
	so the caller never holds it, and the mail goes to nobody else."""
	from frappe.core.doctype.communication.email import _make

	for value in (application, subject, message):
		if not isinstance(value, str):
			frappe.throw(_("Application, subject and message must be strings."))

	row = frappe.db.get_value("LMS Job Application", application, ["job", "user"], as_dict=True)
	if not row or not posted_job(row.job):
		frappe.throw(_("Only the job's poster can email an applicant."), frappe.PermissionError)
	sent = _make(
		doctype="LMS Job Application",
		name=application,
		recipients=get_email_address(row.user),
		subject=subject,
		content=message,
		send_email=1,
		now=True,
		add_signature=False,
	)
	# Not its list of addresses that could not be reached.
	return {"name": sent["name"]}


def posted_job(job: str) -> bool:
	"""Whether the caller posted `job`, or moderates the site."""
	if has_moderator_role():
		return True
	return bool(job) and frappe.db.get_value("Job Opportunity", job, "owner") == frappe.session.user


def sanitize_job_filters(filters, or_filters):
	ALLOWED_FILTERS = ("status", "type", "work_mode", "country")
	ALLOWED_OR_FILTERS = ("job_title", "company_name", "location")

	filters = {f: v for f, v in (filters or {}).items() if f in ALLOWED_FILTERS}
	or_filters = {f: v for f, v in (or_filters or {}).items() if f in ALLOWED_OR_FILTERS}
	for field, value in (filters | or_filters).items():
		check_filter_value(field, value)

	if not sees_every_job():
		if "status" not in filters:
			filters["status"] = "Open"
		elif not asks_only_open(filters["status"]):
			filters["owner"] = frappe.session.user

	return filters, or_filters


def sees_every_job() -> bool:
	return is_site_administrator() or "Moderator" in frappe.get_roles()


def can_see_job(status: str, owner: str) -> bool:
	"""A closed post is for its poster and staff; everyone else sees open posts. Guests see none
	when the site turns guest access off."""
	if not guest_access_allowed():
		return False
	return status == "Open" or owner == frappe.session.user or sees_every_job()


def asks_only_open(status) -> bool:
	"""Whether a status filter, in any spelling, can match nothing but Open posts.
	Anything else could reach a closed post, so the caller is held to their own."""
	values = status
	if isinstance(status, list | tuple) and len(status) == 2:
		operator, values = status
		if not isinstance(operator, str) or operator.lower() not in ("=", "in"):
			return False
	if not isinstance(values, list | tuple):
		values = [values]
	return list(values) == ["Open"]


# nosemgrep: security.guest-whitelisted-method - pre-existing grant, unchanged by this branch; guests are served only when guest access is on. Flagged only because the body changed.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(list)
def get_job_opportunities(
	filters: dict = None,
	or_filters: dict = None,
	start: int = 0,
	page_length: int = 40,
	limit_start: int = None,
	limit_page_length: int = None,
):
	if limit_page_length is not None:
		page_length = limit_page_length
	if limit_start is not None:
		start = limit_start
	start, page_length = max(cint(start), 0), resolve_page_length(page_length, default=40)
	filters, or_filters = sanitize_job_filters(filters, or_filters)

	jobs = frappe.get_all(
		"Job Opportunity",
		filters=filters,
		or_filters=or_filters,
		fields=[
			"job_title",
			"location",
			"country",
			"type",
			"work_mode",
			"company_name",
			"company_logo",
			"name",
			"creation",
			"description",
		],
		start=start,
		page_length=page_length,
		order_by="creation desc",
	)

	for job in jobs:
		job.description = frappe.utils.strip_html_tags(job.description)
		job.applicants = frappe.db.count("LMS Job Application", {"job": job.name})
	return jobs


# nosemgrep: security.guest-whitelisted-method - pre-existing grant, unchanged by this branch; guests are served only when guest access is on. Flagged only because the body changed.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(int)
def get_job_opportunities_count(filters: dict = None, or_filters: dict = None):
	filters, or_filters = sanitize_job_filters(filters, or_filters)
	return frappe.db.count("Job Opportunity", filters, or_filters)


# nosemgrep: security.guest-whitelisted-method - pre-existing grant, unchanged by this branch; guests are served only when guest access is on. Flagged only because the body changed.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(frappe._dict)
def get_chart_details():
	details = frappe._dict()
	details.enrollments = frappe.db.count("LMS Enrollment")
	details.courses = frappe.db.count(
		"LMS Course",
		{
			"published": 1,
			"upcoming": 0,
		},
	)
	details.users = frappe.db.count("User", {"enabled": 1, "name": ["not in", ("Administrator", "Guest")]})
	details.completions = frappe.db.count("LMS Enrollment", {"progress": ["like", "%100%"]})
	details.certifications = frappe.db.count("LMS Certificate", {"published": 1})
	return details


def get_file_info(file_url):
	"""Get file info for the given file URL."""
	file_info = frappe.db.get_value(
		"File", {"file_url": file_url}, ["file_name", "file_size", "file_url"], as_dict=1
	)
	return file_info


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - returns the site name and logos every public page already shows
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
def get_branding():
	"""Get branding details."""
	fields = ["app_name"]
	image_fields = ["banner_image", "footer_logo", "favicon", "app_logo"]
	fields = fields + image_fields
	settings = frappe._dict()

	for field in fields:
		value = frappe.get_cached_value("Website Settings", None, field)
		if field in image_fields and value:
			# A logo kept as an asset path has no File row; send its URL so it is not lost.
			file_info = get_file_info(value) or {"file_name": value.rsplit("/", 1)[-1], "file_url": value}
			settings.update({field: json.loads(json.dumps(file_info))})
		else:
			settings.update({field: value})

	return settings


@frappe.whitelist()
def get_unsplash_photos(keyword: str = None):
	if keyword is not None and not isinstance(keyword, str):
		frappe.throw(_("Keyword must be a string."))

	from lms.unsplash import get_by_keyword, get_list

	if keyword:
		return get_by_keyword(keyword)

	# Cache only a non-empty result. get_value(generator=...) would store the
	# empty list an unconfigured site returns, so adding the access key later
	# would keep serving nothing until someone cleared the cache by hand.
	photos = frappe.cache().get_value("unsplash_photos")
	if not photos:
		photos = get_list()
		if photos:
			frappe.cache().set_value("unsplash_photos", photos)

	return photos


@frappe.whitelist()
def get_evaluator_details(evaluator: str):
	# Same rule as the writes: your own, or anyone's if you are a Moderator. A
	# role check alone let any Batch Evaluator read every other evaluator's
	# schedule, unavailability and calendar. The profile page's redirect is
	# client-side, so it stops nobody calling the endpoint directly.
	evaluator = enforce_evaluator_access(evaluator)

	# Reading must not write. Saving a Course Evaluator runs
	# CourseEvaluator.validate_evaluator_role, which *grants* the target the
	# Batch Evaluator role. This endpoint is reached with whatever user the
	# profile page is showing. The record is created on the first write instead
	# (see get_owned_evaluator_doc), where it is a deliberate act.
	if frappe.db.exists("Course Evaluator", {"evaluator": evaluator}):
		doc = frappe.get_doc("Course Evaluator", evaluator)
	else:
		doc = frappe.new_doc("Course Evaluator")
		doc.evaluator = evaluator

	return {
		"slots": doc.as_dict(),
		"calendar": get_evaluator_calendar(evaluator),
		"google_enabled": is_google_calendar_enabled(),
		# Says whether the empty state links to Google Settings or asks for an admin.
		"can_configure_google": bool(frappe.has_permission("Google Settings", "write")),
		# Evaluator Schedule holds bare wall-clock times and the whole booking
		# pipeline reads them as system time, so the editor has to say so.
		"timezone": format_timezone(get_system_timezone()),
		# schedule_evals only puts bookings on the evaluator's calendar when this is on.
		"evaluation_invites": bool(
			frappe.db.get_single_value("LMS Settings", "send_calendar_invite_for_evaluations")
		),
		"can_configure_invites": bool(frappe.has_permission("LMS Settings", "write")),
	}


def get_evaluator_calendar(evaluator: str):
	"""Read-only. Provisioning moved to ensure_evaluator_calendar: creating a
	Google Calendar document is a write, and this runs on a plain GET of the
	profile page."""
	calendar = frappe.db.get_value(
		"Google Calendar",
		{"user": evaluator},
		["name", "enable", "calendar_name", "push_to_google_calendar", "refresh_token"],
		as_dict=1,
	)
	if not calendar:
		return None

	# Authorised means Google gave a refresh token. An authorization code alone
	# is left behind when the token exchange fails, and sends nothing.
	calendar.is_authorized = bool(calendar.pop("refresh_token"))
	# Connected means bookings reach Google. Only the owner's page asks Google
	# whether the token still works; nobody else is shown the calendar section.
	calendar.connected = bool(
		calendar.is_authorized
		and calendar.enable
		and calendar.push_to_google_calendar
		and (evaluator != frappe.session.user or google_still_authorizes(calendar.name))
	)
	return calendar


GOOGLE_TOKEN_CHECK_CACHE = "lms_google_calendar_token_ok"


def google_still_authorizes(calendar: str) -> bool:
	"""A token revoked from the Google account, or expired, stays stored here.
	Asking Google for an access token is the only way to tell, so the answer is
	cached rather than asked on every page load."""
	key = f"{GOOGLE_TOKEN_CHECK_CACHE}:{calendar}"
	cached = frappe.cache.get_value(key)
	if cached is not None:
		return bool(cached)

	settings = frappe.get_cached_doc("Google Settings")
	try:
		response = request_google_access_token(settings, calendar)
	except Exception:
		# Google out of reach is not Google saying no. Ask again in a minute,
		# not on every load while each try waits out the timeout.
		frappe.cache.set_value(key, 1, expires_in_sec=60)
		return True

	valid = response.get("error") != "invalid_grant"
	frappe.cache.set_value(key, int(valid), expires_in_sec=600)
	return valid


def request_google_access_token(settings, calendar: str) -> dict:
	import requests
	from frappe.integrations.google_oauth import GoogleOAuth

	return requests.post(
		GoogleOAuth.OAUTH_URL,
		data={
			"client_id": settings.client_id,
			"client_secret": settings.get_password(fieldname="client_secret", raise_exception=False),
			"refresh_token": get_decrypted_password(
				"Google Calendar", calendar, "refresh_token", raise_exception=False
			),
			"grant_type": "refresh_token",
		},
		timeout=5,
	).json()


def is_google_calendar_enabled() -> bool:
	settings = frappe.get_cached_doc("Google Settings")
	# The same three GoogleCalendar.validate needs before it lets a calendar save.
	return bool(settings.enable and settings.client_id and settings.client_secret)


def get_own_calendar_doc():
	"""The caller's Google Calendar, created on first use. Evaluators manage
	only their own; anyone else's goes through Settings."""
	if not is_google_calendar_enabled():
		frappe.throw(
			_("Google Calendar is not set up on this site yet. Ask your site administrator to turn it on.")
		)
	return frappe.get_doc("Google Calendar", ensure_evaluator_calendar())


EVALUATOR_CALENDAR_FIELDS = {"enable", "calendar_name", "push_to_google_calendar"}


@frappe.whitelist(methods=["POST"])
def update_evaluator_calendar(fieldname: str, value: str | int | None = None):
	"""Save one setting of the caller's own Google Calendar. Evaluators are
	portal users with no write permission on Google Calendar, so this is their
	only way to change it, and it never reaches anyone else's."""
	if fieldname not in EVALUATOR_CALENDAR_FIELDS:
		frappe.throw(_("{0} cannot be changed.").format(fieldname))

	calendar = get_own_calendar_doc()
	if fieldname == "calendar_name":
		rename_own_calendar(calendar.name, value)
	else:
		calendar.set(fieldname, 1 if cint(value) else 0)
		# nosemgrep: lms-unjustified-ignore-permissions - own calendar only (get_own_calendar_doc); portal evaluators have no Google Calendar write permission
		calendar.save(ignore_permissions=True)
	return get_evaluator_calendar(frappe.session.user)


def rename_own_calendar(current: str, value) -> None:
	"""The calendar's name is its record name (autoname field:calendar_name),
	so changing it is a rename, as in Settings."""
	value = cstr(value).strip()
	if not value:
		frappe.throw(_("Give your calendar a name."))
	if len(value) > 140:
		frappe.throw(_("Keep the calendar name under 140 characters."))
	if value == current:
		return
	if frappe.db.exists("Google Calendar", value):
		frappe.throw(_("Another calendar already has this name. Pick a different one."))

	rename_on_google(current, value)

	# A sign-in started before the rename finishes against the calendar by name.
	# Read first: renaming clears the cache.
	pending = get_pending_sign_in(frappe.session.user)
	signing_in = bool(pending) and pending["calendar"] == current
	# The token check is cached by name too; without it the next load asks Google.
	token_key = f"{GOOGLE_TOKEN_CHECK_CACHE}:{current}"
	token_ok = frappe.cache.get_value(token_key)
	token_ttl = frappe.cache.ttl(frappe.cache.make_key(token_key))

	from frappe.model.rename_doc import rename_doc

	# nosemgrep: lms-unjustified-ignore-permissions - own calendar only (get_own_calendar_doc); portal evaluators have no Google Calendar write permission
	rename_doc("Google Calendar", current, value, ignore_permissions=True, show_alert=False)

	if signing_in:
		set_pending_sign_in(frappe.session.user, value, pending["state"])
	frappe.cache.delete_value(token_key)
	if token_ok is not None and token_ttl > 0:
		frappe.cache.set_value(f"{GOOGLE_TOKEN_CHECK_CACHE}:{value}", token_ok, expires_in_sec=token_ttl)


def rename_on_google(current: str, value: str) -> None:
	"""Frappe names the Google calendar only when it first creates it, so a later
	rename has to reach Google too. Done first: if Google refuses, nothing changes."""
	calendar = frappe.db.get_value(
		"Google Calendar", current, ["google_calendar_id", "refresh_token"], as_dict=True
	)
	if not (calendar.google_calendar_id and calendar.refresh_token):
		# Not on Google yet; it is created there under the new name.
		return

	from frappe.integrations.doctype.google_calendar.google_calendar import get_google_calendar_object

	try:
		google_calendar, _account = get_google_calendar_object(current)
		google_calendar.calendars().patch(
			calendarId=calendar.google_calendar_id, body={"summary": value}
		).execute()
	except Exception:
		frappe.log_error(title=f"Could not rename Google Calendar {current}")
		frappe.throw(_("Google Calendar didn't take the new name. Try again in a few minutes."))


EVALUATOR_CALENDAR_CACHE = "lms_evaluator_calendar_authorization"


def get_pending_sign_in(user: str) -> dict | None:
	pending = frappe.cache.get_value(f"{EVALUATOR_CALENDAR_CACHE}:{user}")
	# A sign-in started before `state` existed was stored as the calendar name
	# alone; it can't be checked, so it is treated as none.
	return pending if isinstance(pending, dict) else None


def set_pending_sign_in(user: str, calendar: str, state: str):
	frappe.cache.set_value(
		f"{EVALUATOR_CALENDAR_CACHE}:{user}", {"calendar": calendar, "state": state}, expires_in_sec=900
	)


@frappe.whitelist(methods=["POST"])
def authorize_evaluator_calendar():
	"""Start Google sign-in for the caller's own calendar.

	Frappe's authorize_access checks desk write permission, which portal
	evaluators don't have. The redirect URI must stay Frappe's callback, since
	that is the one registered with Google; lms overrides the callback (see
	google_calendar_callback) to finish the flow for these users.
	"""
	from frappe.integrations.doctype.google_calendar.google_calendar import get_authentication_url

	calendar = get_own_calendar_doc()
	# Keyed by user, unlike Frappe's single shared slot, so two people signing
	# in at once can't swap calendars. It expires so an abandoned sign-in can't
	# capture a later one started from the desk. Google hands `state` back, so the
	# callback knows the code came from this sign-in and not from a link someone
	# sent with a code for their own Google account.
	state = frappe.generate_hash(length=32)
	set_pending_sign_in(frappe.session.user, calendar.name, state)

	client_id = frappe.get_cached_doc("Google Settings").client_id
	auth = get_authentication_url(client_id=client_id, redirect_uri=google_callback_uri())
	parts = urlsplit(auth["url"])
	params = dict(parse_qsl(parts.query, keep_blank_values=True))
	# Ask Google for the account chooser as well as consent: without select_account,
	# multi-account browsers silently pick the default account (authuser=0), which
	# fails on domain-restricted Workspace apps and prevents switching after Disconnect.
	params["prompt"] = "select_account consent"
	params["state"] = state
	auth["url"] = urlunsplit(parts._replace(query=urlencode(params)))
	return auth


def google_callback_uri() -> str:
	from frappe.integrations.doctype.google_calendar.google_calendar import google_callback
	from frappe.utils import get_request_site_address

	# Frappe version-16 registers its own Google Calendar callback in the `?cmd=` form,
	# so the Slots tab sign-in must send the same redirect URI or Google refuses it.
	return (
		f"{get_request_site_address(full_address=True)}"
		f"?cmd={google_callback.__module__}.{google_callback.__qualname__}"
	)


@frappe.whitelist()
def google_calendar_callback(code: str | None = None, state: str | None = None):
	"""Overrides Frappe's google_callback. A sign-in started from the Slots tab
	is finished here and lands back on it; every other sign-in goes to Frappe's
	own callback unchanged."""
	import secrets

	from frappe.integrations.doctype.google_calendar import google_calendar as frappe_google_calendar

	user = frappe.session.user
	pending = get_pending_sign_in(user) if user != "Guest" else None
	# A wrong or missing state is not this sign-in: the pending one is kept, so a
	# forged link neither connects someone else's Google account nor cancels it.
	if not (pending and state and secrets.compare_digest(state, pending["state"])):
		# Portal users reach this path only for the Slots tab sign-in (auth.py lets
		# them through for it). Frappe's own callback saves the code onto whichever
		# calendar a desk user last started authorising, and only then checks
		# permission, so it must never run for them.
		if frappe.get_cached_value("User", user, "user_type") != "System User":
			frappe.throw(_("Start the sign-in again from your Slots tab."), frappe.PermissionError)
		# frappe.call drops `state` on Frappe versions whose callback doesn't take it.
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-codeinjection-eval - frappe.call gets Frappe's own callback function, never a name from the request
		return frappe.call(frappe_google_calendar.google_callback, code=code, state=state)

	frappe.cache.delete_value(f"{EVALUATOR_CALENDAR_CACHE}:{user}")
	calendar = frappe.get_doc("Google Calendar", pending["calendar"])
	if calendar.user != user:
		frappe.throw(_("This calendar is not yours."), frappe.PermissionError)

	authorized = bool(code) and save_calendar_tokens(calendar, code)
	if authorized:
		# Google comes back with a GET, whose writes Frappe rolls back unless told
		# to commit. Lost, the calendar would stay disconnected, and Google's code
		# is single use.
		frappe.local.flags.commit = True

	username = frappe.db.get_value("User", user, "username")
	location = get_lms_route(f"user/{username}/slots")
	if not authorized:
		location += "?calendar=failed"
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = location


def save_calendar_tokens(calendar, code: str) -> bool:
	"""Swap Google's one-time code for a refresh token, as Frappe's
	authorize_access does, without its desk permission check."""
	import requests
	from frappe.integrations.google_oauth import GoogleOAuth

	settings = frappe.get_cached_doc("Google Settings")
	try:
		response = requests.post(
			GoogleOAuth.OAUTH_URL,
			data={
				"code": code,
				"client_id": settings.client_id,
				"client_secret": settings.get_password(fieldname="client_secret", raise_exception=False),
				"redirect_uri": google_callback_uri(),
				"grant_type": "authorization_code",
			},
			timeout=30,
		).json()
	except Exception:
		frappe.log_error(title="Google Calendar authorization failed")
		return False

	if not response.get("refresh_token"):
		frappe.log_error(title="Google Calendar authorization failed", message=frappe.as_json(response))
		return False

	calendar.authorization_code = code
	calendar.refresh_token = response["refresh_token"]
	# Connect is the only switch the Slots tab offers, and bookings need both on.
	calendar.enable = 1
	calendar.push_to_google_calendar = 1
	frappe.cache.delete_value(f"{GOOGLE_TOKEN_CHECK_CACHE}:{calendar.name}")
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own calendar, checked in google_calendar_callback
	calendar.save(ignore_permissions=True)
	return True


@frappe.whitelist(methods=["POST"])
def disconnect_evaluator_calendar():
	"""Revoke and forget the caller's Google token, so a later Connect may use another
	account. `enable` goes off too: bookings check only it and would fail with no token.
	No role gate, so a former evaluator can still revoke."""
	name = frappe.db.get_value("Google Calendar", {"user": frappe.session.user}, "name")
	if not name:
		frappe.throw(_("You have no Google Calendar to disconnect."), frappe.DoesNotExistError)

	token = get_decrypted_password("Google Calendar", name, "refresh_token", raise_exception=False)
	if token:
		revoke_google_token(token)

	for fieldname in ("refresh_token", "authorization_code", "next_sync_token"):
		remove_encrypted_password("Google Calendar", name, fieldname)
	# Not doc.save(): GoogleCalendar.validate refuses while Google Settings is
	# off, and disconnecting has to work then too.
	frappe.db.set_value(
		"Google Calendar",
		name,
		{
			"enable": 0,
			"refresh_token": None,
			"authorization_code": None,
			"next_sync_token": None,
			"google_calendar_id": None,
		},
	)
	frappe.cache.delete_value(f"{GOOGLE_TOKEN_CHECK_CACHE}:{name}")
	return get_evaluator_calendar(frappe.session.user)


GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"


def revoke_google_token(token: str) -> None:
	"""Best effort: the token is forgotten here whatever Google says, and the
	user can still remove access from their Google account."""
	import requests

	try:
		response = requests.post(GOOGLE_REVOKE_URL, data={"token": token}, timeout=10)
	except Exception:
		frappe.log_error(title="Could not revoke Google Calendar access")
		return
	# 400 invalid_token: Google had already revoked it.
	if response.status_code not in (200, 400):
		frappe.log_error(title="Could not revoke Google Calendar access", message=response.text)


@frappe.whitelist(methods=["POST"])
def ensure_evaluator_calendar():
	"""Create the caller's own Google Calendar record, on demand.

	Batch Evaluators are portal users without create permission on Google
	Calendar (only System Manager / Desk User have it), so it is provisioned on
	their behalf, but only for themselves, and only when they ask for it by
	starting the authorisation flow.
	"""
	frappe.only_for("Batch Evaluator")
	user = frappe.session.user

	existing = frappe.db.get_value("Google Calendar", {"user": user}, "name")
	if existing:
		return existing

	calendar = frappe.new_doc("Google Calendar")
	calendar.update({"user": user, "calendar_name": get_email_address(user)})
	frappe.db.savepoint("create_calendar")
	try:
		calendar.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		frappe.db.rollback(save_point="create_calendar")
		return frappe.db.get_value("Google Calendar", {"user": user}, "name")

	return calendar.name


EVALUATOR_ROLES = ["Batch Evaluator", "Moderator"]
EVALUATOR_SLOT_FIELDS = {"day", "start_time", "end_time"}
EVALUATOR_UNAVAILABILITY_FIELDS = {"unavailable_from", "unavailable_to"}
EVALUATOR_SLOT_DAYS = {
	"Monday",
	"Tuesday",
	"Wednesday",
	"Thursday",
	"Friday",
	"Saturday",
	"Sunday",
}


def validate_evaluator_name(evaluator: str) -> str:
	if not isinstance(evaluator, str) or not evaluator.strip():
		frappe.throw(_("Evaluator is required."))
	return evaluator.strip()


def enforce_evaluator_access(evaluator: str) -> str:
	"""View your own availability, or anyone's as a Moderator; writes are owner-only
	(get_owned_evaluator_doc). The role gate matters too: without it anyone could name
	themselves and reach the write path, which provisions a Course Evaluator and its role."""
	frappe.only_for(EVALUATOR_ROLES)
	return check_evaluator_access(validate_evaluator_name(evaluator))


def check_evaluator_access(evaluator: str) -> str:
	if evaluator != frappe.session.user and "Moderator" not in frappe.get_roles():
		frappe.throw(_("You can only see or change your own availability."), frappe.PermissionError)

	if not frappe.db.exists("User", evaluator):
		frappe.throw(_("Evaluator {0} not found").format(evaluator), frappe.DoesNotExistError)

	# Only a Batch Evaluator can be picked as a course or batch evaluator (that
	# role and the Course Evaluator record move together), so nobody else has
	# availability to keep. A Moderator gives the role from the Roles tab.
	if "Batch Evaluator" not in frappe.get_roles(evaluator):
		frappe.throw(
			_("{0} doesn't have the Batch Evaluator role, so they have no availability to set.").format(
				get_fullname(evaluator)
			),
			frappe.PermissionError,
			title=_("Not an evaluator"),
		)

	return evaluator


def get_owned_evaluator_doc(evaluator: str, create: bool = False):
	"""Resolve the caller's own availability for a write; naming anyone else,
	a Moderator included, is refused. `create` only on add/save, after their
	arguments are validated: saving a Course Evaluator grants Batch Evaluator."""
	evaluator = validate_evaluator_name(evaluator)
	if evaluator != frappe.session.user:
		frappe.throw(_("You can only change your own availability."), frappe.PermissionError)
	frappe.only_for(EVALUATOR_ROLES)
	evaluator = check_evaluator_access(evaluator)

	if frappe.db.exists("Course Evaluator", evaluator):
		return frappe.get_doc("Course Evaluator", evaluator)

	if not create:
		frappe.throw(
			_("{0} has no availability set up yet.").format(get_fullname(evaluator)), frappe.DoesNotExistError
		)

	doc = frappe.new_doc("Course Evaluator")
	doc.evaluator = evaluator
	# `autoname: field:evaluator` makes the evaluator the primary key, so a
	# concurrent first write is a duplicate rather than a second row.
	frappe.db.savepoint("create_evaluator")
	try:
		doc.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		frappe.db.rollback(save_point="create_evaluator")
		return frappe.get_doc("Course Evaluator", evaluator)

	return doc


def validate_slot_time(value: str) -> str:
	"""`get_time` raises a bare ValueError from dateutil on junk, which reaches
	the client as a 500 instead of a message."""
	if not isinstance(value, str) or not value.strip():
		frappe.throw(_("A time is required."))

	try:
		get_time(value.strip())
	except Exception:
		frappe.throw(_("{0} is not a valid time.").format(value))

	return value.strip()


def validate_unavailability_date(value: str | None) -> str | None:
	"""Clearing a date is legitimate; an unparseable one must not reach the
	Date column, where it fails at SQL time."""
	if value is None or (isinstance(value, str) and not value.strip()):
		return None

	if not isinstance(value, str):
		frappe.throw(_("A date is required."))

	try:
		getdate(value.strip())
	except Exception:
		frappe.throw(_("{0} is not a valid date.").format(value))

	return value.strip()


def get_owned_slot(doc, slot: str | int):
	"""Resolve a slot *within* the caller's own schedule.

	Looking the row up by name alone would let a valid actor point a write at
	someone else's row; the slot has to belong to the evaluator they passed.
	Evaluator Schedule rows are autoincrement-named, so the identifier arrives
	as a number from JSON. Compare as strings rather than trusting the type.
	"""
	if slot is None or not str(slot).strip():
		frappe.throw(_("Slot is required."))

	for row in doc.schedule:
		if str(row.name) == str(slot).strip():
			return row

	frappe.throw(_("That slot does not belong to this evaluator."), frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
def add_evaluator_slot(evaluator: str, day: str, start_time: str, end_time: str):
	if day not in EVALUATOR_SLOT_DAYS:
		frappe.throw(_("{0} is not a valid day.").format(day))

	start_time = validate_slot_time(start_time)
	end_time = validate_slot_time(end_time)

	# Validated first: this is the call that creates the record, and creating it
	# makes the target an evaluator.
	doc = get_owned_evaluator_doc(evaluator, create=True)

	doc.append("schedule", {"day": day, "start_time": start_time, "end_time": end_time})
	doc.save(ignore_permissions=True)
	return doc.schedule[-1].name


@frappe.whitelist(methods=["POST"])
def update_evaluator_slot(evaluator: str, slot: str | int, fieldname: str, value: str):
	doc = get_owned_evaluator_doc(evaluator)
	row = get_owned_slot(doc, slot)

	if fieldname not in EVALUATOR_SLOT_FIELDS:
		frappe.throw(_("{0} cannot be changed.").format(fieldname))

	if fieldname == "day":
		if value not in EVALUATOR_SLOT_DAYS:
			frappe.throw(_("{0} is not a valid day.").format(value))
	else:
		value = validate_slot_time(value)

	row.set(fieldname, value)
	doc.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def delete_evaluator_slot(evaluator: str, slot: str | int):
	doc = get_owned_evaluator_doc(evaluator)
	row = get_owned_slot(doc, slot)

	doc.remove(row)
	doc.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def set_evaluator_unavailability(evaluator: str, fieldname: str, value: str | None = None):
	doc = get_owned_evaluator_doc(evaluator)

	if fieldname not in EVALUATOR_UNAVAILABILITY_FIELDS:
		frappe.throw(_("{0} cannot be changed.").format(fieldname))

	doc.set(fieldname, validate_unavailability_date(value))
	doc.save(ignore_permissions=True)


EVALUATOR_MAX_SLOTS = 100


def validate_schedule_row(row, position: int) -> dict:
	if not isinstance(row, dict):
		frappe.throw(_("Row {0} of the schedule is not a time range.").format(position))

	day = row.get("day")
	if day not in EVALUATOR_SLOT_DAYS:
		frappe.throw(_("Row {0}: {1} is not a valid day.").format(position, day))

	return {
		"day": day,
		"start_time": validate_slot_time(row.get("start_time")),
		"end_time": validate_slot_time(row.get("end_time")),
	}


@frappe.whitelist(methods=["POST"])
def save_evaluator_availability(
	schedule: list, unavailable_from: str | None = None, unavailable_to: str | None = None
):
	"""Replace the caller's weekly schedule and time off in one save. Always the
	caller's own: a Moderator reviews other evaluators' availability, never edits
	it here."""
	if not isinstance(schedule, list):
		frappe.throw(_("Schedule must be a list of time ranges."))
	if len(schedule) > EVALUATOR_MAX_SLOTS:
		frappe.throw(_("Keep the schedule under {0} time ranges.").format(EVALUATOR_MAX_SLOTS))

	rows = [validate_schedule_row(row, position) for position, row in enumerate(schedule, start=1)]
	unavailable_from = validate_unavailability_date(unavailable_from)
	unavailable_to = validate_unavailability_date(unavailable_to)
	if bool(unavailable_from) != bool(unavailable_to):
		frappe.throw(_("Set both dates of the time off, or clear it."), title=_("Time off incomplete"))

	doc = get_owned_evaluator_doc(frappe.session.user, create=True)
	doc.schedule = []
	for row in rows:
		doc.append("schedule", row)
	doc.unavailable_from = unavailable_from
	doc.unavailable_to = unavailable_to
	# nosemgrep: lms-unjustified-ignore-permissions - caller's own record only (get_owned_evaluator_doc on session user); evaluators have no Course Evaluator write permission
	doc.save(ignore_permissions=True)
	return get_evaluator_details(frappe.session.user)


@frappe.whitelist()
def get_certified_participants(
	filters: dict = None,
	start: int = 0,
	page_length: int = 40,
	limit_start: int = None,
	limit_page_length: int = None,
):
	if limit_page_length is not None:
		page_length = limit_page_length
	if limit_start is not None:
		start = limit_start
	start, page_length = max(cint(start), 0), resolve_page_length(page_length, default=40)
	query = get_certification_query(filters)
	# Many members share an issue date; ordering by member too keeps the order, and
	# so each page, the same on every load.
	query = (
		query.orderby("issue_date", order=frappe.qb.desc).orderby("member").offset(start).limit(page_length)
	)
	participants = query.run(as_dict=True)
	for participant in participants:
		details = get_certified_participant_details(participant.member)
		participant.update(details)
		participant.pop("member", None)

	return participants


def get_certified_participant_details(member: str):
	# Only what the list itself shows: an unpublished certificate is not public.
	count = frappe.db.count("LMS Certificate", {"member": member, "published": 1})
	details = frappe.db.get_value(
		"User",
		member,
		["full_name", "user_image", "username", "creation", "headline", "open_to"],
		as_dict=1,
	)
	details["certificate_count"] = count
	return details


def get_certification_query(filters: dict = None):
	Certificate = frappe.qb.DocType("LMS Certificate")
	User = frappe.qb.DocType("User")

	query = (
		frappe.qb.from_(Certificate)
		.select(Certificate.member, fn.Max(Certificate.issue_date).as_("issue_date"))
		.join(User)
		.on(Certificate.member == User.name)
		.where(Certificate.published == 1)
		.where(User.enabled == 1)
		.groupby(Certificate.member)
	)

	if filters:
		for field, value in filters.items():
			if field == "category":
				query = query.where(
					Certificate.course_title.like(f"%{value}%") | Certificate.batch_title.like(f"%{value}%")
				)
			if field == "member_name":
				# The SPA sends ["like", "%text%"]; anything else is matched as a substring
				# rather than indexed into.
				if isinstance(value, list | tuple) and len(value) > 1 and isinstance(value[1], str):
					pattern = value[1]
				else:
					pattern = f"%{cstr(value)}%"
				query = query.where(Certificate.member_name.like(pattern))
			if field == "open_to_work":
				query = query.where(User.open_to == "Work")
			if field == "hiring":
				query = query.where(User.open_to == "Hiring")
	return query


@frappe.whitelist()
def get_count_of_certified_members(filters: dict = None):
	query = get_certification_query(filters)
	result = query.run(as_dict=True)
	return len(result) or 0


@frappe.whitelist()
def get_certification_categories():
	categories = []
	seen = set()
	docs = frappe.get_all(
		"LMS Certificate",
		filters={
			"published": 1,
		},
		fields=["course_title", "batch_title"],
	)

	for doc in docs:
		category = doc.course_title if doc.course_title else doc.batch_title
		if not category or category in seen:
			continue

		seen.add(category)
		categories.append({"label": category, "value": category})
	return categories


@frappe.whitelist()
def get_all_users(doctype: str, docname: str) -> dict:
	"""Who a reply under `docname` may mention, keyed by username: the lesson's
	course or the batch, its enrolled members and its staff. A User's name is their
	login email, so it is never part of the answer."""
	frappe.only_for(["Moderator", "Course Creator", "Batch Evaluator"])
	if doctype not in ("Course Lesson", "LMS Batch"):
		return {}
	if not can_access_topic(doctype, docname):
		frappe.throw(_("You do not have access to this discussion."), frappe.PermissionError)

	people = discussion_people(doctype, docname)
	if not people:
		return {}
	users = frappe.get_all(
		"User",
		{"name": ["in", list(people)], "enabled": 1},
		["username", "full_name", "user_image"],
	)
	return {user.username: user for user in users if user.username}


def discussion_people(doctype: str, docname: str) -> set:
	if doctype == "Course Lesson":
		course = frappe.db.get_value("Course Lesson", docname, "course")
		members = frappe.get_all("LMS Enrollment", {"course": course}, pluck="member")
		return set(members) | tagged_staff("LMS Course", course)

	members = frappe.get_all("LMS Batch Enrollment", {"batch": docname}, pluck="member")
	# Every Grader and live class conductor, not just the default evaluator on the
	# Batch Course rows. A Grader row kept after its site role was revoked opens nothing.
	people = frappe.get_all(
		"LMS Role Assignment",
		{"parent": docname, "parenttype": "LMS Batch", "parentfield": "people"},
		pluck="member",
		distinct=True,
	)
	staff = {user for user in people if can_author_batch(docname, user=user)}
	return set(members) | tagged_staff("LMS Batch", docname) | staff


def tagged_staff(doctype: str, docname: str) -> set:
	return set(
		frappe.get_all("Course Instructor", {"parent": docname, "parenttype": doctype}, pluck="instructor")
	)


@frappe.whitelist()
def search_currencies(
	doctype: str,
	txt: str,
	searchfield: str | None = None,
	start: int = 0,
	page_len: int = 10,
	filters: dict | str | None = None,
):
	"""search_link `query` for the pricing pickers: LMS roles cannot read Currency."""
	frappe.only_for(["Moderator", "Course Creator", "Batch Evaluator", "System Manager"])
	if not isinstance(txt, str):
		frappe.throw(_("Search text must be text."))

	return frappe.get_all(
		"Currency",
		filters={"enabled": 1, "name": ["like", f"%{txt}%"]},
		fields=["name"],
		order_by="name",
		limit_start=cint(start),
		limit_page_length=cint(page_len),
		as_list=True,
	)


# nosemgrep: security.guest-whitelisted-method - pre-existing grant, unchanged by this branch; the endpoint gates itself (a guest on a site with allow_guest_access off gets a bare []). Flagged only because semgrep ci re-scans the whole function when its body changes.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@guest_access_required(list)
def get_sidebar_settings():
	lms_settings = frappe.get_single("LMS Settings")
	rows = get_sidebar_rows(lms_settings)
	sidebar_items = frappe._dict()

	# The seven legacy keys, derived from the rows that replaced them. Emitted
	# for anything not updated in this change; the rows are the contract.
	# Seeded from the Check fields first so a site whose patch has not run yet
	# still gets an answer rather than seven missing keys.
	for field in LEGACY_VISIBILITY_FIELDS:
		sidebar_items[field] = cint(lms_settings.get(field))
	for row in rows:
		if row["name1"] in LEGACY_VISIBILITY_FIELDS:
			sidebar_items[row["name1"]] = 0 if row["hidden"] else 1

	sidebar_items.sidebar_rows = rows
	sidebar_items.web_pages = [
		frappe._dict(
			web_page=row["web_page"],
			route=row["to"],
			label=row["label"],
			icon=row["icon"],
			name=row["name"],
			to=row["to"],
		)
		for row in rows
		if row["item_type"] == "Web Page" and not row["hidden"]
	]

	return sidebar_items


@frappe.whitelist(methods=["POST"])
def update_sidebar_item(webpage: str, icon: str | None = None):
	"""Add a published Web Page to the sidebar, or re-icon one already there.

	The only writer the "New" dialog has. It appends to LMS Settings and saves
	the parent, so validate_sidebar_items assigns the row its id and idx and the
	target checks run — the sidebar then folds the new row into "More" like any
	other web page.
	"""
	frappe.only_for("Moderator")

	if not frappe.db.exists("Web Page", {"name": webpage, "published": 1}):
		frappe.throw(_("{0} is not a published web page.").format(frappe.bold(webpage)))

	settings = frappe.get_single("LMS Settings")
	existing = next(
		(row for row in settings.sidebar_items if row.item_type == "Web Page" and row.web_page == webpage),
		None,
	)
	if existing:
		existing.icon = icon
	else:
		settings.append("sidebar_items", {"item_type": "Web Page", "web_page": webpage, "icon": icon})

	settings.save()
	return get_sidebar_settings()


@frappe.whitelist(methods=["POST"])
def save_sidebar_items(rows: list):
	"""Replace the sidebar table, and nothing else on LMS Settings.

	The settings page edits one cached LMS Settings document shared by every
	panel, and a document save sends every field that is dirty on it, so saving
	the sidebar from there also commits whatever another panel left unsaved.
	"""
	frappe.only_for("Moderator")

	if isinstance(rows, str):
		rows = frappe.parse_json(rows)
	if not isinstance(rows, list):
		frappe.throw(_("Sidebar rows must be a list."))

	settings = frappe.get_single("LMS Settings")
	settings.set("sidebar_items", [])
	for index, row in enumerate(rows):
		if not isinstance(row, dict):
			frappe.throw(_("Each sidebar row must be an object."))
		item = {field: row.get(field) for field in ROW_FIELDS}
		item["idx"] = index + 1
		settings.append("sidebar_items", item)

	settings.save()
	return get_sidebar_settings()


@frappe.whitelist(methods=["POST"])
def delete_sidebar_item(webpage: str):
	frappe.only_for("Moderator")
	return frappe.db.delete(
		"LMS Sidebar Item",
		{
			"web_page": webpage,
			"parenttype": "LMS Settings",
			"parentfield": "sidebar_items",
			"parent": "LMS Settings",
		},
	)


@frappe.whitelist(methods=["POST"])
def delete_lesson(lesson: str, chapter: str):
	course = frappe.db.get_value("Course Chapter", chapter, "course")
	if not can_author_course(course):
		frappe.throw(_("You do not have permission to delete this lesson."), frappe.PermissionError)

	if not frappe.db.exists("Lesson Reference", {"parent": chapter, "lesson": lesson}):
		frappe.throw(_("This lesson is not in that chapter."))
	if frappe.db.get_value("LMS Course", course, "ai_status"):
		# A course built with AI keeps more than the lesson: its Finish, the quiz drafted for a
		# check and the course's minutes, all looked after where its plan removes a lesson.
		from lms.lms.ai.course_learning import remove_lesson

		remove_lesson(lesson)
		return
	_delete_lesson(lesson, chapter)


def _delete_lesson(lesson: str, chapter: str) -> None:
	"""Take the lesson out of its chapter and delete it."""
	lessons = frappe.get_all(
		"Lesson Reference",
		{"parent": chapter},
		pluck="lesson",
		order_by="idx",
	)
	if lesson not in lessons:
		frappe.throw(_("This lesson is not in that chapter."))
	lessons.remove(lesson)
	frappe.db.delete("Lesson Reference", {"parent": chapter, "lesson": lesson})
	update_index(lessons, chapter)
	# Its discussions, progress and watch time go in CourseLesson.on_trash.
	frappe.delete_doc("Course Lesson", lesson)


@frappe.whitelist(methods=["POST"])
def create_lesson(chapter: str, title: str | None = None, content: str | dict | None = None) -> str:
	"""Append a lesson to the chapter, titled `title` or "Untitled lesson", atomically via add_lesson() (inserts the Course Lesson + its Lesson Reference in one request that rolls back together; returns the new docname).

	`content` is the lesson's Editor.js document, as JSON or a dict. It is saved through the
	lesson, so it is cleaned and its quizzes and assignments are checked as in the editor."""
	if not isinstance(chapter, str):
		frappe.throw(_("Chapter must be a string."))
	title = _clean_lesson_title(title)
	course = frappe.db.get_value("Course Chapter", chapter, "course")
	if not course:
		frappe.throw(_("Invalid chapter."))
	if not can_author_course(course):
		frappe.throw(_("You do not have permission to add a lesson."), frappe.PermissionError)

	idx = frappe.db.count("Lesson Reference", {"parent": chapter}) + 1
	lesson = add_lesson(title or _("Untitled lesson"), chapter, course, idx)
	if content is not None:
		doc = frappe.get_doc("Course Lesson", lesson)
		doc.content = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
		doc.save()
	return lesson


def _clean_lesson_title(title: str | None) -> str | None:
	if title is None:
		return None
	if not isinstance(title, str):
		frappe.throw(_("Lesson title must be a string."))
	title = title.strip()
	if not title:
		frappe.throw(_("Lesson title cannot be empty."))
	max_length = _new_lesson_title_max_length()
	if len(title) > max_length:
		frappe.throw(_("Lesson title cannot be longer than {0} characters.").format(max_length))
	return title


def _new_lesson_title_max_length() -> int:
	"""Course Lesson autonames "{####} {title}" into a 140-character name column, so the
	title gets whatever the next number of the shared "" series leaves."""
	series = frappe.qb.DocType("Series")
	current = frappe.qb.from_(series).select(series.current).where(series.name == "").run()
	next_number = cint(current[0][0]) + 1 if current else 1
	return 140 - len(f"{next_number:04d} ")


@frappe.whitelist(methods=["POST"])
def update_lesson_index(lesson: str, sourceChapter: str, targetChapter: str, idx: int):
	source_course = frappe.db.get_value("Course Chapter", sourceChapter, "course")
	# The lesson's own course too: an outline row alone proves nothing about the lesson it names.
	if not (can_author_course(source_course) and can_author_course(resolve_lesson_course(lesson))):
		frappe.throw(_("You do not have permission to modify this lesson."), frappe.PermissionError)

	if sourceChapter != targetChapter:
		target_course = frappe.db.get_value("Course Chapter", targetChapter, "course")
		if not target_course:
			frappe.throw(_("Chapter {0} does not exist.").format(targetChapter), frappe.DoesNotExistError)
		if not can_author_course(target_course):
			frappe.throw(_("You do not have permission to modify this lesson."), frappe.PermissionError)

	hasMoved = sourceChapter == targetChapter
	target_course = source_course
	if not hasMoved:
		target_course = frappe.db.get_value("Course Chapter", targetChapter, "course")
		if not can_author_course(target_course):
			frappe.throw(_("You do not have permission to modify this lesson."), frappe.PermissionError)

	update_source_chapter(lesson, sourceChapter, idx, hasMoved)
	if not hasMoved:
		update_target_chapter(lesson, targetChapter, idx)
		# The lesson's own chapter/course must follow it, or progress checks
		# that read Course Lesson directly keep using the old course.
		frappe.db.set_value("Course Lesson", lesson, {"chapter": targetChapter, "course": target_course})


def update_source_chapter(lesson: str, chapter: str, idx: int, hasMoved: bool = False):
	lessons = frappe.get_all(
		"Lesson Reference",
		{
			"parent": chapter,
		},
		pluck="lesson",
		order_by="idx",
	)

	lessons.remove(lesson)
	if not hasMoved:
		frappe.db.delete("Lesson Reference", {"parent": chapter, "lesson": lesson})
	else:
		lessons.insert(idx, lesson)

	update_index(lessons, chapter)


def update_target_chapter(lesson: str, chapter: str, idx: int):
	lessons = frappe.get_all(
		"Lesson Reference",
		{
			"parent": chapter,
		},
		pluck="lesson",
		order_by="idx",
	)

	lessons.insert(idx, lesson)
	new_lesson_reference = frappe.new_doc("Lesson Reference")
	new_lesson_reference.update(
		{
			"lesson": lesson,
			"parent": chapter,
			"parenttype": "Course Chapter",
			"parentfield": "lessons",
		}
	)
	new_lesson_reference.insert()
	update_index(lessons, chapter)


def update_index(lessons: list, chapter: str):
	for row in lessons:
		frappe.db.set_value(
			"Lesson Reference", {"lesson": row, "parent": chapter}, "idx", lessons.index(row) + 1
		)


@frappe.whitelist(methods=["POST"])
def update_chapter_index(chapter: str, course: str, idx: int):
	"""Update the index of a chapter within a course"""

	if not can_author_course(course):
		frappe.throw(_("You do not have permission to modify this chapter."), frappe.PermissionError)

	chapters = frappe.get_all(
		"Chapter Reference",
		{"parent": course},
		pluck="chapter",
		order_by="idx",
	)

	if chapter in chapters:
		chapters.remove(chapter)

	chapters.insert(idx, chapter)

	for i, chapter_name in enumerate(chapters):
		frappe.db.set_value("Chapter Reference", {"chapter": chapter_name, "parent": course}, "idx", i + 1)


# Matches SETTINGS_PAGE_LENGTH in the frontend, which pages `start` by this.
MEMBERS_PAGE_LENGTH = 13

MEMBER_FIELDS = ["name", "email", "full_name", "user_image", "username", "last_active"]


def member_roles(member: str) -> list[str]:
	roles = frappe.get_all(
		"Has Role",
		{
			"parent": member,
			"parenttype": "User",
		},
		pluck="role",
	)
	return [role for role in LMS_ROLES if role in roles]


@frappe.whitelist()
def get_member(member: str):
	"""One member by exact name, for the member edit form.

	get_members is a paginated search that also hides disabled users, so it
	cannot answer "give me this one row": a member past the first page, or a
	disabled one, came back empty and left the form unable to save.
	"""
	frappe.only_for(["Moderator"])

	if not isinstance(member, str):
		frappe.throw(_("Invalid member."), frappe.ValidationError)

	member = member.strip()
	if not member or member in ["Administrator", "Guest"]:
		frappe.throw(_("Invalid member."), frappe.ValidationError)

	row = frappe.db.get_value("User", member, MEMBER_FIELDS, as_dict=True)
	if not row:
		frappe.throw(_("Member {0} does not exist.").format(member), frappe.DoesNotExistError)

	row.roles = member_roles(row.name)
	return row


@frappe.whitelist()
def get_members(start: int = 0, search: str = None, role: str = "All", limit_page_length: int | str = None):
	frappe.only_for(["Moderator"])

	lms_roles = LMS_ROLES
	if not isinstance(role, str) or role not in (["All"] + lms_roles):
		frappe.throw(_("Invalid role filter."), frappe.ValidationError)
	if search is not None and not isinstance(search, str):
		frappe.throw(_("Invalid search query."), frappe.ValidationError)

	filters = [
		["enabled", "=", 1],
		["name", "not in", ["Administrator", "Guest"]],
	]
	or_filters = {}

	if role != "All":
		role_users = frappe.get_all("Has Role", {"role": role, "parenttype": "User"}, pluck="parent")
		if not role_users:
			return []
		filters.append(["name", "in", role_users])

	if search:
		or_filters["full_name"] = ["like", f"%{search}%"]
		or_filters["email"] = ["like", f"%{search}%"]

	members = frappe.get_all(
		"User",
		filters=filters,
		fields=MEMBER_FIELDS,
		or_filters=or_filters,
		page_length=resolve_page_length(limit_page_length, default=MEMBERS_PAGE_LENGTH),
		start=start,
	)

	for member in members:
		member.roles = member_roles(member.name)

	return members


def check_app_permission():
	"""Check if the user has permission to access the app."""
	if frappe.session.user == "Administrator":
		return True

	return has_lms_role()


@frappe.whitelist(methods=["POST"])
def save_evaluation_details(
	member: str,
	course: str,
	date_value: str,
	start_time: str,
	end_time: str,
	status: str,
	batch_name: str = None,
	rating: float = 0,
	summary: str = None,
):
	"""
	Save the grading of one evaluation; a member's other attempts keep their own.
	"""
	frappe.only_for(["Batch Evaluator", "Moderator"])
	user = frappe.session.user
	if has_moderator_role():
		evaluator = get_evaluator(course, batch_name)
	elif can_evaluate(user, member, course, batch_name):
		evaluator = user
	else:
		frappe.throw(
			_("You are not the assigned evaluator for this course and batch."),
			frappe.PermissionError,
		)

	# Serialise saves per member; the locking read below then sees rows another
	# request committed after this one's snapshot.
	frappe.db.get_value("User", member, "name", for_update=True)
	evaluation = frappe.db.get_value(
		"LMS Certificate Evaluation",
		{
			"member": member,
			"course": course,
			"batch_name": batch_name or ("is", "not set"),
			"date": date_value,
			"start_time": start_time,
		},
		"name",
		for_update=True,
	)
	if not evaluator:
		# A Moderator correcting a row on a course with no assigned evaluator keeps
		# its grader, who would otherwise lose the row.
		evaluator = (
			evaluation and frappe.db.get_value("LMS Certificate Evaluation", evaluation, "evaluator")
		) or user

	details = {
		"date": date_value,
		"start_time": start_time,
		"end_time": end_time,
		"status": status,
		"rating": rating / 5,
		"summary": summary,
		"batch_name": batch_name,
		# Whoever grades now owns the row: a reassigned evaluator regrades their
		# predecessor's evaluation, and the write check reads this field.
		"evaluator": evaluator,
	}

	if evaluation:
		doc = frappe.get_doc("LMS Certificate Evaluation", evaluation, for_update=True)
		doc.update(details)
		doc.save()
		return doc.name
	else:
		doc = frappe.new_doc("LMS Certificate Evaluation")
		details.update(
			{
				"member": member,
				"course": course,
			}
		)
		doc.update(details)
		doc.insert()
		return doc.name


@frappe.whitelist()
def get_evaluation_attempts(member: str, course: str, batch_name: str | None = None) -> list[dict]:
	"""A member's graded evaluations, latest first, whoever graded them, so the one grading
	the next can compare."""
	frappe.only_for(["Batch Evaluator", "Moderator"])
	if not has_moderator_role() and not can_evaluate(frappe.session.user, member, course, batch_name):
		frappe.throw(
			_("You are not the assigned evaluator for this course and batch."),
			frappe.PermissionError,
		)
	return frappe.get_all(
		"LMS Certificate Evaluation",
		{
			"member": member,
			"course": course,
			"batch_name": batch_name or ("is", "not set"),
			"status": ["in", ["Pass", "Fail"]],
		},
		["name", "date", "start_time", "status", "rating", "summary", "evaluator_name"],
		order_by="date desc, start_time desc",
	)


@frappe.whitelist(methods=["POST"])
def save_certificate_details(
	member: str,
	issue_date: str,
	template: str,
	course: str = None,
	batch_name: str = None,
	expiry_date: str = None,
	published: bool = True,
):
	"""
	Save certificate details for a member against a course.
	"""
	frappe.only_for(["Batch Evaluator", "Moderator"])
	if not has_moderator_role() and not evaluates_certificate(
		course, batch_name, member, frappe.session.user
	):
		frappe.throw(
			_("You are not the assigned evaluator for this course and batch."),
			frappe.PermissionError,
		)
	# A Grader issues under their own name; a Moderator under the course's evaluator.
	user = frappe.session.user
	evaluator = user if is_grader(user, course, batch_name) else get_evaluator(course, batch_name) or user

	frappe.db.get_value("User", member, "name", for_update=True)
	certificate = frappe.db.get_value(
		"LMS Certificate",
		{"member": member, "course": course, "batch_name": batch_name or ("is", "not set")},
		"name",
		for_update=True,
	)

	details = {
		"published": published,
		"issue_date": issue_date,
		"expiry_date": expiry_date,
		"template": template,
		"batch_name": batch_name,
	}

	if certificate:
		doc = frappe.get_doc("LMS Certificate", certificate, for_update=True)
		doc.update(details)
		doc.save()
		return doc.name
	else:
		doc = frappe.new_doc("LMS Certificate")
		details.update(
			{
				"member": member,
				"course": course,
				"evaluator": evaluator,
			}
		)
		doc.update(details)
		doc.insert()
		return doc.name


@frappe.whitelist(methods=["POST"])
def delete_documents(doctype: str, documents: list):
	frappe.only_for("Moderator")
	meta = frappe.get_meta(doctype)
	non_lms_allowed = ["Payment Gateway", "Email Template"]
	if meta.module != "LMS" and doctype not in non_lms_allowed:
		frappe.throw(_("Deletion not allowed for {0}").format(doctype))
	for doc in documents:
		if not isinstance(doc, str) or not doc.strip():
			frappe.throw(_("Invalid document name"))
		frappe.delete_doc(doctype, doc)


@frappe.whitelist()
def get_payment_gateway_details(payment_gateway: str):
	"""The fields of a gateway's settings, and the document the form loads their values from."""
	frappe.only_for("Moderator")
	gateway = frappe.get_doc("Payment Gateway", payment_gateway)

	doctype = f"{payment_gateway} Settings"
	docname = doctype
	if gateway.gateway_controller is not None:
		doctype = gateway.gateway_settings
		docname = gateway.gateway_controller

	if not frappe.db.exists("DocType", doctype) or not frappe.db.exists(doctype, docname):
		frappe.throw(_("{0} Settings not found").format(payment_gateway))
	frappe.has_permission(doctype, "read", throw=True)

	return {
		"fields": get_transformed_fields(frappe.get_meta(doctype).fields),
		"doctype": doctype,
		"docname": docname,
	}


def get_transformed_fields(meta: list):
	transformed_fields = []
	for row in meta:
		if row.fieldtype not in ["Column Break", "Section Break"]:
			if row.fieldtype in ["Attach", "Attach Image"]:
				fieldtype = "Upload"
			elif row.fieldtype == "Check":
				fieldtype = "checkbox"
			else:
				fieldtype = row.fieldtype

			field = {
				"label": row.label,
				"name": row.fieldname,
				"type": fieldtype,
			}

			if row.reqd:
				field["reqd"] = 1

			if row.options:
				field["options"] = row.options

			if row.default:
				field["default"] = row.default

			if row.description:
				field["description"] = row.description

			transformed_fields.append(field)

	return transformed_fields


@frappe.whitelist()
def get_new_gateway_fields(doctype: str):
	frappe.only_for("Moderator")
	try:
		meta = frappe.get_meta(doctype).fields
	except Exception:
		frappe.throw(_("{0} not found").format(doctype))

	transformed_fields = get_transformed_fields(meta)

	return transformed_fields


@frappe.whitelist()
def get_announcements(batch: str):
	from lms.lms.permissions import can_author_batch

	is_batch_student = frappe.db.exists(
		"LMS Batch Enrollment", {"batch": batch, "member": frappe.session.user}
	)
	if not (is_batch_student or can_author_batch(batch)):
		frappe.throw(
			_("You do not have permission to access announcements for this batch."), frappe.PermissionError
		)

	communications = frappe.get_all(
		"Communication",
		filters={
			"reference_doctype": "LMS Batch",
			"reference_name": batch,
			"communication_type": "Communication",
			"communication_medium": "Email",
			"sent_or_received": "Sent",
			# Staff mail one colleague from the batch too; only a broadcast is an announcement.
			"lms_batch_announcement": 1,
		},
		fields=[
			"subject",
			"content",
			"recipients",
			"cc",
			"communication_date",
			"sender",
			"sender_full_name",
			"user",
		],
		order_by="communication_date desc",
	)
	# Only mail the batch's own staff sent is an announcement.
	senders = {row.user for row in communications if row.user}
	staff = {user for user in senders if can_author_batch(batch, user=user)}
	communications = [row for row in communications if row.user in staff]

	for communication in communications:
		communication.image = frappe.get_cached_value("User", communication.pop("user"), "user_image")

	return hide_user_emails(communications, "sender", "recipients", "cc")


def get_batch_members(batch: str) -> list[str]:
	return frappe.get_all("LMS Batch Enrollment", filters=batch_learners(batch), pluck="member")


@frappe.whitelist(methods=["POST"])
def send_batch_announcement(batch: str, subject: str, content: str, reply_to: str):
	"""BCC every student of the batch. Their addresses are looked up here, so the
	author never holds them."""
	for value in (batch, subject, content, reply_to):
		if not isinstance(value, str):
			frappe.throw(_("Batch, subject, content and reply-to must be strings."))

	frappe.has_permission("LMS Batch", "email", doc=batch, throw=True)
	if not get_batch_members(batch):
		frappe.throw(_("No students in this batch"))

	# Queued: saving the Communication for a large batch outlasts the proxy timeout.
	digest = hashlib.sha256(f"{subject}\n{content}".encode()).hexdigest()[:16]
	frappe.enqueue(
		_send_batch_announcement,
		queue="long",
		job_id=f"lms-batch-announcement-{batch}-{digest}",
		deduplicate=True,
		now=frappe.in_test,
		batch=batch,
		subject=subject,
		content=content,
		reply_to=reply_to,
	)


def _send_batch_announcement(batch: str, subject: str, content: str, reply_to: str):
	from frappe.core.doctype.communication.email import _make

	communication = _make(
		doctype="LMS Batch",
		name=batch,
		recipients=reply_to,
		bcc=", ".join(get_email_addresses(get_batch_members(batch))),
		subject=subject,
		content=content,
		send_email=1,
		add_signature=False,
	)
	frappe.db.set_value(
		"Communication", communication["name"], "lms_batch_announcement", 1, update_modified=False
	)


@frappe.whitelist(methods=["POST"])
def generate_batch_certificates(batch: str, details: dict) -> dict:
	"""One certificate per student of the batch, inserted under the caller's own
	LMS Certificate permissions. Returns the failures rather than stopping at one."""
	if not isinstance(batch, str):
		frappe.throw(_("Batch must be a string."))
	if isinstance(details, str):
		details = json.loads(details)
	if not isinstance(details, dict):
		frappe.throw(_("Details must be an object."))

	frappe.has_permission("LMS Batch", "read", doc=batch, throw=True)
	fields = ("issue_date", "expiry_date", "template", "published", "course", "evaluator")
	values = {field: details.get(field) for field in fields}

	results = [_insert_batch_certificate(batch, member, values) for member in get_batch_members(batch)]
	errors = [error for error in results if error]
	return {"created": len(results) - len(errors), "errors": errors}


def _insert_batch_certificate(batch: str, member: str, values: dict) -> str | None:
	"""The error message if the insert fails, else None."""
	frappe.db.savepoint("batch_certificate")
	try:
		frappe.get_doc(
			{"doctype": "LMS Certificate", "batch_name": batch, "member": member, **values}
		).insert()
	except (frappe.ValidationError, frappe.PermissionError) as e:
		frappe.db.rollback(save_point="batch_certificate")
		return str(e) or _("Unable to generate certificate")
	finally:
		frappe.clear_messages()


@frappe.whitelist(methods=["POST"])
def delete_course(course: str):
	_validate_name_type(course, _("Course"))
	if not can_author_course(course):
		frappe.throw(_("You do not have permission to delete this course."), frappe.PermissionError)
	_require_existing("LMS Course", course)
	frappe.delete_doc("LMS Course", course)


def _validate_name_type(name: str, label: str):
	if not isinstance(name, str):
		frappe.throw(_("{0} must be a string.").format(label))


def _require_existing(doctype: str, name: str):
	"""An empty name would reach the delete as no filter at all and match every row."""
	if not name or not frappe.db.exists(doctype, name):
		frappe.throw(_("{0} {1} does not exist.").format(_(doctype), name), frappe.DoesNotExistError)


@frappe.whitelist(methods=["POST"])
def delete_batch(batch: str):
	_validate_name_type(batch, _("Batch"))
	if not can_instruct_batch(batch):
		frappe.throw(_("You do not have permission to delete this batch."), frappe.PermissionError)
	_require_existing("LMS Batch", batch)
	# nosemgrep: lms-unjustified-ignore-permissions - can_instruct_batch is the gate; a tagged Course Creator holds no delete DocPerm
	frappe.delete_doc("LMS Batch", batch, ignore_permissions=True)


def give_discussions_permission():
	doctypes = ["Discussion Topic", "Discussion Reply"]
	roles = ["LMS Student", "Course Creator", "Moderator", "Batch Evaluator"]
	for doctype in doctypes:
		for role in roles:
			if not frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": role}):
				frappe.get_doc(
					{
						"doctype": "Custom DocPerm",
						"parent": doctype,
						"role": role,
						"read": 1,
						"write": 1,
						"create": 1,
						"delete": 1,
						"if_owner": 0 if role == "Moderator" else 1,
					}
				).save()


# Pinned to POST by .github/semgrep/security.yml's lms-mutating-whitelist-needs-post:
# validate_csrf_token returns early on GET, and the SCORM extraction's writes to disk
# outlive frappe's GET auto-rollback.
@frappe.whitelist(methods=["POST"])
def upsert_chapter(
	title: str, course: str, is_scorm_package: bool = False, scorm_package: dict = None, name: str = None
):
	if not isinstance(title, str):
		frappe.throw(_("title must be a string"))
	if not isinstance(course, str):
		frappe.throw(_("course must be a string"))
	if name is not None and not isinstance(name, str):
		frappe.throw(_("name must be a string"))

	if not can_author_course(course):
		frappe.throw(_("You do not have permission to modify this chapter."), frappe.PermissionError)

	values = frappe._dict({"title": title, "course": course, "is_scorm_package": is_scorm_package})

	if name:
		chapter = frappe.get_doc("Course Chapter", name)
	elif is_scorm_package:
		# extract_package keys the extraction dir off this chapter's own docname
		# (not its title, so two titles can't collide), which a fresh chapter needs
		# first; the whole request rolls back if extraction throws below.
		chapter = frappe.new_doc("Course Chapter")
		chapter.update(values)
		chapter.insert()
	else:
		chapter = None

	if is_scorm_package:
		scorm_package = frappe._dict(scorm_package or {})
		if not scorm_package.get("name"):
			frappe.throw(_("Please attach a SCORM package before saving this chapter."))
		if not isinstance(scorm_package.name, str):
			frappe.throw(_("scorm_package name must be a string"))

		stored = _stored_scorm_values(name, scorm_package.name)
		if stored:
			# The File row was deleted out from under the chapter, or is a co-author's,
			# but the package was already extracted to disk. Extracting it again is not
			# what a title edit asked for, so keep the extraction and let the save
			# through — otherwise the chapter can never be renamed again.
			#
			# With no File, scorm_package is cleared rather than rewritten: it is a Link to
			# File, and save() validates every non-empty Link unconditionally, so
			# putting the missing name back would just trade this error for a
			# LinkValidationError. The chapter stays playable off scorm_package_path.
			values.update(stored)
			if not frappe.db.exists("File", scorm_package.name):
				values["scorm_package"] = None
		else:
			if not may_extract_package(scorm_package.name):
				frappe.throw(_("Upload the SCORM package yourself to use it."), frappe.PermissionError)
			extract_path = extract_package(course, chapter.name, scorm_package)
			values.update(
				{
					"scorm_package": scorm_package.name,
					"scorm_package_path": _scorm_url(extract_path),
					"manifest_file": _scorm_url(get_manifest_file(extract_path)),
					"launch_file": _scorm_url(get_launch_file(extract_path)),
				}
			)

	if chapter is not None:
		chapter.update(values)
		chapter.save()
	else:
		chapter = frappe.new_doc("Course Chapter")
		chapter.update(values)
		chapter.save()

	if not name:
		# Link the new chapter into the outline here (was client-side frappe.client.insert in ChapterModal.vue, which didn't reliably persist on CI); keeps the Chapter Reference atomic with the chapter.
		course_doc = frappe.get_doc("LMS Course", course)
		course_doc.append("chapters", {"chapter": chapter.name})
		course_doc.save()

	if is_scorm_package and not len(chapter.lessons):
		add_lesson(title, chapter.name, course, 1)

	return chapter


def may_extract_package(file_name: str) -> bool:
	"""Learners get the extracted files, so a new package must be the author's own upload."""
	owner = frappe.db.get_value("File", file_name, "owner")
	if not owner or owner == frappe.session.user:
		return bool(owner)
	return bool(has_moderator_role() or is_site_administrator()) and frappe.has_permission(
		"File", "read", file_name
	)


def _stored_scorm_values(name: str | None, posted_package: str) -> dict | None:
	"""The extraction already on `name`, when `posted_package` cannot be extracted.

	Returns None — meaning "extract normally" — unless all three hold:

	- this is an edit of an existing chapter,
	- the File behind the posted package is gone or is not the caller's to use,
	- and the caller posted the package the chapter already has.

	That last condition is what keeps this to the rename case. Without it, a
	creator replacing a package whose File row happened to be missing would get a
	success response and a chapter still serving the old content.
	"""
	if not name or may_extract_package(posted_package):
		return None
	stored = frappe.db.get_value(
		"Course Chapter",
		name,
		["scorm_package", "scorm_package_path", "manifest_file", "launch_file"],
		as_dict=True,
	)
	if not stored or not stored.get("scorm_package_path"):
		return None
	if stored.get("scorm_package") != posted_package:
		return None
	return stored


def _scorm_url(abs_path: str) -> str:
	"""Map an extracted SCORM disk path (<site>/private/scorm/...) to the location-independent "/scorm/<course>/<title>/..." URL stored on Course Chapter. Same shape legacy public chapters have, so no DB change."""
	rel = os.path.relpath(abs_path, frappe.get_site_path("private"))
	return "/" + rel.replace(os.sep, "/")


def _scorm_extract_path(course: str, title: str) -> str:
	"""Resolve the SCORM extraction dir, contained to this course's directory (an attacker-controlled chapter title must not traverse out → cross-course overwrite / same-origin stored XSS)."""
	scorm_root = os.path.realpath(frappe.get_site_path("private", "scorm"))
	course_root = os.path.realpath(frappe.get_site_path("private", "scorm", course))

	# The course segment must resolve strictly inside the scorm root, never the root itself (empty/"." course).
	if not course_root.startswith(scorm_root + os.sep):
		frappe.throw(_("Invalid course or chapter name"))

	# A "/" only joins segments; "", "." or ".." as one is a traversal attempt
	# and must be rejected, not sanitised into something that merges two chapters.
	segments = title.split("/")
	if any(segment in ("", ".", "..") for segment in segments):
		frappe.throw(_("Invalid course or chapter name"))

	# Must resolve strictly inside the course dir; belt-and-suspenders against
	# anything the segment check above didn't anticipate.
	extract_path = os.path.realpath(os.path.join(course_root, "-".join(segments)))
	if not extract_path.startswith(course_root + os.sep):
		frappe.throw(_("Invalid course or chapter name"))

	return extract_path


def extract_package(course: str, title: str, scorm_package: dict):
	package = frappe.get_doc("File", scorm_package.name)
	zip_path = package.get_full_path()
	extract_path = _scorm_extract_path(course, title)

	# Extract to a sibling of the real dir and only swap it in once every check
	# passes, so a rejected replacement never touches the chapter's working files.
	tmp_path = f"{extract_path}.tmp-{frappe.generate_hash(length=8)}"
	try:
		with zipfile.ZipFile(zip_path, "r") as zf:
			validate_archive(zf)

			dest = os.path.realpath(tmp_path)
			for info in zf.infolist():
				# Reject symlink entries outright: a symlink + a path through it could escape the course dir once materialised.
				if stat.S_ISLNK(info.external_attr >> 16):
					frappe.throw(_("Invalid file path in package"))
				target = os.path.realpath(os.path.join(tmp_path, info.filename))
				if not target.startswith(dest + os.sep) and target != dest:
					frappe.throw(_("Invalid file path in package"))
			zf.extractall(tmp_path)

		# Resolve the manifest now, while a hostile/malformed one still leaves the
		# chapter's existing package (at extract_path) untouched. A package with no
		# manifest at all is unchanged behaviour: get_launch_file returns None for it.
		get_launch_file(tmp_path)

		if os.path.exists(extract_path):
			shutil.rmtree(extract_path)
		shutil.move(tmp_path, extract_path)
	except Exception:
		if os.path.exists(tmp_path):
			shutil.rmtree(tmp_path)
		raise

	return extract_path


def check_for_malicious_code(zip_path):
	suspicious_patterns = [
		# Unsafe inline JavaScript
		r'on(click|load|mouseover|error|submit|focus|blur|change|keyup|keydown|keypress|resize)=".*?"',  # Inline event handlers (e.g., onerror, onclick)
		r'<script.*?src=["\']http',  # External script tags
		r"eval\(",  # Usage of eval()
		r"Function\(",  # Usage of Function constructor
		r"(btoa|atob)\(",  # Base64 encoding/decoding
		# Dangerous XML patterns
		r"<!ENTITY",  # XXE-related
		r"<\?xml-stylesheet .*?>",  # External stylesheets in XML
	]

	with zipfile.ZipFile(zip_path, "r") as zf:
		for file_name in zf.namelist():
			if file_name.endswith((".html", ".js", ".xml")):
				with zf.open(file_name) as file:
					content = file.read().decode("utf-8", errors="ignore")
					for pattern in suspicious_patterns:
						if re.search(pattern, content):
							frappe.throw(_("Suspicious pattern found in {0}: {1}").format(file_name, pattern))


def get_manifest_file(extract_path: str):
	manifest_file = None
	for root, _dirs, files in os.walk(extract_path):
		for file in files:
			if file == "imsmanifest.xml":
				manifest_file = os.path.join(root, file)
				break
		if manifest_file:
			break
	return manifest_file


def get_launch_file(extract_path: str):
	launch_file = None
	manifest_file = get_manifest_file(extract_path)

	if manifest_file:
		with open(manifest_file) as file:
			data = file.read()
			dom = parseString(data)
			resource = dom.getElementsByTagName("resource")
			for res in resource:
				if (
					res.getAttribute("adlcp:scormtype") == "sco"
					or res.getAttribute("adlcp:scormType") == "sco"
				):
					launch_file = res.getAttribute("href")
					break

		if launch_file:
			launch_file = os.path.join(os.path.dirname(manifest_file), launch_file)

	return launch_file


def add_lesson(title: str, chapter: str, course: str, idx: int):
	lesson = frappe.new_doc("Course Lesson")
	lesson.update(
		{
			"title": title,
			"chapter": chapter,
			"course": course,
		}
	)
	lesson.insert()

	lesson_reference = frappe.new_doc("Lesson Reference")
	lesson_reference.update(
		{
			"lesson": lesson.name,
			"idx": idx,
			"parent": chapter,
			"parenttype": "Course Chapter",
			"parentfield": "lessons",
		}
	)
	lesson_reference.insert()

	return lesson.name


@frappe.whitelist(methods=["POST"])
def delete_chapter(chapter: str):
	_validate_name_type(chapter, _("Chapter"))
	_require_existing("Course Chapter", chapter)
	course = frappe.db.get_value("Course Chapter", chapter, "course")
	if not can_author_course(course):
		frappe.throw(_("You do not have permission to delete this chapter."), frappe.PermissionError)
	if frappe.db.get_value("LMS Course", course, "ai_status"):
		# The plan's lessons leave one at a time, so Finish stays and their quizzes go with them.
		from lms.lms.ai import course_plan, learner

		outline = learner.Outline(course)
		if any(course_plan.plan_kind(outline, row.name) for row in outline.lessons if row.chapter == chapter):
			frappe.throw(
				_("This chapter holds the lessons the plan made. Remove them one at a time instead."),
				title=_("Cannot Delete Chapter"),
			)
	frappe.delete_doc("Course Chapter", chapter)


def delete_scorm_package(chapter: str):
	"""Remove the package this chapter extracted, and nothing else: scorm_package_path is a plain field any course writer can set."""
	course, stored = frappe.db.get_value("Course Chapter", chapter, ["course", "scorm_package_path"])
	if not stored:
		return

	# Packages extracted before 68e7b210e live under public/scorm, everything since under private/scorm.
	dirs = {root: _scorm_package_dir(root, course, stored) for root in ("private", "public")}
	if not any(dirs.values()):
		return

	# Compare resolved directories, not raw strings: "/scorm/C/Shared" and
	# "/scorm/C/./Shared" name the same package but would not string-match.
	sibling_paths = frappe.get_all(
		"Course Chapter", filters={"course": course, "name": ["!=", chapter]}, pluck="scorm_package_path"
	)
	for sibling in sibling_paths:
		if not sibling:
			continue
		sibling_dirs = {root: _scorm_package_dir(root, course, sibling) for root in dirs}
		if any(package_dir and package_dir == sibling_dirs[root] for root, package_dir in dirs.items()):
			return

	# Removed once the delete commits, so a delete refused later in this transaction
	# still finds its package.
	package_dirs = [package_dir for package_dir in dirs.values() if package_dir]
	frappe.db.after_commit.add(lambda: _remove_dirs(package_dirs))


def _remove_dirs(dirs: list[str]):
	for path in dirs:
		if os.path.isdir(path):
			shutil.rmtree(path)


def _scorm_package_dir(root: str, course: str, stored: str) -> str | None:
	"""The directory "/scorm/<course>/<title>" names under <site>/<root>/scorm, or None unless it is exactly one package of `course`."""
	segments = [segment for segment in stored.strip("/").split("/") if segment not in ("", ".")]
	if len(segments) != 3 or segments[0] != "scorm" or segments[1] != course:
		return None

	course_root = os.path.join(os.path.realpath(frappe.get_site_path(root, "scorm")), course)
	package_dir = os.path.realpath(os.path.join(course_root, segments[2]))
	# Checked after symlinks resolve, so neither segment can point the rmtree elsewhere.
	if os.path.dirname(package_dir) != course_root:
		return None
	return package_dir


@frappe.whitelist(methods=["POST"])
def mark_lesson_progress(course: str, chapter_number: int, lesson_number: int):
	chapter_name = frappe.get_value("Chapter Reference", {"parent": course, "idx": chapter_number}, "chapter")
	lesson_name = frappe.get_value(
		"Lesson Reference", {"parent": chapter_name, "idx": lesson_number}, "lesson"
	)
	save_progress(lesson_name, course)
	# save_progress can decline without raising: no enrollment, or the lesson's
	# requirements are not met yet. Report whether the lesson is now complete.
	return bool(
		frappe.db.exists(
			"LMS Course Progress",
			{"lesson": lesson_name, "member": frappe.session.user, "status": "Complete"},
		)
	)


@frappe.whitelist()
def get_heatmap_data(member: str, base_days: int = 200):
	"""A learner's activity by day. For the learner, a Moderator, or staff of a
	course or batch the learner is in; a role alone reaches nobody."""
	from lms.lms.permissions import can_view_member_activity

	# The whitelist's type hints refuse a non-string member before this runs.
	member = resolve_user(member)
	if not can_view_member_activity(member):
		frappe.throw(_("You do not have permission to access heatmap data."), frappe.PermissionError)

	base_date, start_date, number_of_days, days = calculate_date_ranges(cint(base_days))
	date_count = initialize_date_count(days)

	lesson_completions, quiz_submissions, assignment_submissions = fetch_activity_data(member, start_date)
	count_dates(lesson_completions, date_count)
	count_dates(quiz_submissions, date_count)
	count_dates(assignment_submissions, date_count)

	heatmap_data, labels, total_activities, weeks = prepare_heatmap_data(
		start_date, number_of_days, date_count
	)

	return {
		"heatmap_data": heatmap_data,
		"labels": labels,
		"total_activities": total_activities,
		"weeks": weeks,
	}


def calculate_date_ranges(base_days: int):
	today = format_date(now(), "YYYY-MM-dd")
	day_today = get_datetime(today).strftime("%w")
	padding_end = 6 - cint(day_today)

	base_date = add_days(today, -base_days)
	day_of_base_date = cint(get_datetime(base_date).strftime("%w"))
	start_date = add_days(base_date, -day_of_base_date)
	number_of_days = base_days + day_of_base_date + padding_end
	days = [add_days(start_date, i) for i in range(number_of_days + 1)]

	return base_date, start_date, number_of_days, days


def initialize_date_count(days: list):
	return {format_date(day, "YYYY-MM-dd"): 0 for day in days}


def fetch_activity_data(member: str, start_date: str):
	lesson_completions = frappe.get_all(
		"LMS Course Progress",
		fields=["creation"],
		filters={"member": member, "creation": [">=", start_date], "status": "Complete"},
	)

	quiz_submissions = frappe.get_all(
		"LMS Quiz Submission",
		fields=["creation"],
		filters={"member": member, "creation": [">=", start_date]},
	)

	assignment_submissions = frappe.get_all(
		"LMS Assignment Submission",
		fields=["creation"],
		filters={"member": member, "creation": [">=", start_date]},
	)

	return lesson_completions, quiz_submissions, assignment_submissions


def count_dates(data: list, date_count: dict):
	for entry in data:
		date_value = format_date(entry.creation, "YYYY-MM-dd")
		if date_value in date_count:
			date_count[date_value] += 1


def prepare_heatmap_data(start_date: str, number_of_days: int, date_count: dict):
	days_of_week = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
	heatmap_data = {day: [] for day in days_of_week}
	week_count = -(number_of_days // -7)
	labels = [None] * week_count
	last_seen_month = None
	sorted_dates = sorted(date_count.keys())

	for date_value in sorted_dates:
		activity_count = date_count[date_value]
		day_of_week = get_datetime(date_value).strftime("%a")
		current_month = get_datetime(date_value).strftime("%b")
		column_index = get_week_difference(start_date, date_value)

		if 0 <= column_index < week_count:
			heatmap_data[day_of_week].append(
				{
					"date": date_value,
					"count": activity_count,
					"label": f"{activity_count} activities on {format_date(date_value, 'dd MMM')}",
				}
			)

			if last_seen_month != current_month:
				labels[column_index] = current_month
				last_seen_month = current_month

	for index, label in enumerate(labels):
		if not label:
			labels[index] = ""

	formatted_heatmap_data = [{"name": day, "data": heatmap_data[day]} for day in days_of_week]

	total_activities = sum(date_count.values())
	return formatted_heatmap_data, labels, total_activities, week_count


def get_week_difference(start_date: str, current_date: str) -> int:
	diff_in_days = date_diff(current_date, start_date)
	return diff_in_days // 7


@frappe.whitelist()
def get_notifications(filters: dict = None):
	filters = frappe._dict(filters or {})
	# Always scoped to the session user. No IDOR surface; only an optional read flag from the client is honoured.
	query_filters = {"for_user": frappe.session.user}
	if "read" in filters:
		query_filters["read"] = 1 if filters.read else 0

	notifications = frappe.get_all(
		"Notification Log",
		filters=query_filters,
		fields=["name", "subject", "from_user", "link", "read", "creation", "type"],
		order_by="creation desc",
		limit_page_length=50,
	)

	# Batch-fetch sender details in a single query instead of one per row.
	sender_names = list({n.from_user for n in notifications if n.from_user})
	senders = {}
	if sender_names:
		for sender in frappe.get_all(
			"User",
			filters={"name": ["in", sender_names]},
			fields=["name", "full_name", "user_image", "username"],
		):
			senders[sender.pop("name")] = sender

	for notification in notifications:
		notification["from_user_details"] = senders.get(notification.from_user, {})

	return hide_user_emails(notifications, "from_user")


@frappe.whitelist(methods=["GET", "POST"])
def get_unread_notification_count() -> int:
	"""How many of the caller's notifications are unread."""
	return frappe.db.count("Notification Log", {"for_user": frappe.session.user, "read": 0})


# nosemgrep: security.guest-whitelisted-method - pre-existing grant; this branch only adds the primary currency, which every public price already shows. Flagged only because the body changed.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
def get_lms_settings():
	allowed_fields = [
		"allow_guest_access",
		"prevent_skipping_videos",
		"contact_us_email",
		"contact_us_url",
		"livecode_url",
		"disable_pwa",
		"allow_job_posting",
		"demo_data_present",
		"lesson_dwell_time",
		"enforce_video_completion",
		"enforce_quiz_completion",
		"enforce_assignment_completion",
	]

	settings = frappe._dict()
	for field in allowed_fields:
		settings[field] = frappe.get_cached_value("LMS Settings", None, field)

	settings["is_payments_app_installed"] = "payments" in frappe.get_installed_apps()
	settings["primary_currency"] = get_primary_currency()
	settings["embeds"] = get_embed_config()

	return settings


@frappe.whitelist(methods=["POST"])
def cancel_evaluation(evaluation: dict):
	name = frappe._dict(evaluation).name
	# The name of one booking, as text.
	member = isinstance(name, str) and frappe.db.get_value("LMS Certificate Request", name, "member")
	if not member or member != frappe.session.user:
		frappe.throw(_("You do not have permission to cancel this evaluation."), frappe.PermissionError)

	request = frappe.get_doc("LMS Certificate Request", name)
	request.validate_cancellation()
	# The link is dropped with the status, or it would block the delete below.
	frappe.db.set_value(request.doctype, request.name, {"status": "Cancelled", "event": None})
	if request.event and frappe.db.exists("Event", request.event):
		delete_evaluation_event(request.event)


def delete_evaluation_event(event: str):
	for communication in frappe.get_all(
		"Communication", {"reference_doctype": "Event", "reference_name": event}, pluck="name"
	):
		# nosemgrep: lms-unjustified-ignore-permissions - the Event's own; learners hold no Communication delete
		frappe.delete_doc("Communication", communication, ignore_permissions=True)
	# nosemgrep: lms-unjustified-ignore-permissions - the Event LMS made for the booking its member cancels
	frappe.delete_doc("Event", event, ignore_permissions=True)


@rate_limit(limit=5, seconds=24 * 60 * 60, user_based=True)
def count_contact_message():
	"""Refuse a user's 6th message to the contact address in a day."""


@frappe.whitelist(methods=["POST"])
def send_contact_us_email(subject: str, content: str) -> str:
	"""Email the address configured in LMS Settings, images and all.

	The recipient is read here rather than taken from the request, which is what
	the browser's old call to frappe.core.doctype.communication.email.make did.
	That method is still whitelisted and still listed in lms.auth.ALLOWED_PATHS,
	so this closes the path the LMS UI takes, not the method itself.
	"""
	if not isinstance(subject, str) or not isinstance(content, str):
		frappe.throw(_("Subject and message must both be text."))

	if not subject.strip():
		frappe.throw(_("Please add a subject."))

	if not has_message(content):
		frappe.throw(_("Please write a message."))

	recipient = frappe.db.get_single_value("LMS Settings", "contact_us_email")
	if not recipient:
		frappe.throw(_("This site has no contact address. Ask a moderator to set one in LMS Settings."))

	count_contact_message()
	subject = subject.strip()
	message_id = get_string_between("<", get_message_id(), ">")
	# Every field that decides where this goes is set here, not accepted from the request.
	# nosemgrep: lms-unjustified-ignore-permissions - a student holds no create permission on Communication
	communication = frappe.get_doc(
		{
			"doctype": "Communication",
			"communication_type": "Communication",
			"communication_medium": "Email",
			"subject": subject,
			"content": content,
			"sender": get_user_display_id(),
			"sender_full_name": get_fullname(frappe.session.user),
			"recipients": recipient,
			"sent_or_received": "Sent",
			# Without it a reply cannot be threaded back to this record.
			"message_id": message_id,
		}
	).insert(ignore_permissions=True)

	# Built from the stored copy, which Communication sanitizes on save, rather
	# than from the request. The record keeps its `src` URLs, so it still
	# renders in Desk once the files below are attached to it; only the outgoing
	# message carries `embed`. Same split as Helpdesk's HD Ticket.
	body, inline_images = prepare_inline_images(communication.content)
	for image in inline_images:
		attach_file_to_doc(image["filename"], "Communication", communication.name)

	frappe.sendmail(
		recipients=[recipient],
		sender=get_mail_sender(),
		subject=subject,
		content=body,
		inline_images=inline_images,
		communication=communication.name,
		message_id=message_id,
	)
	return communication.name


@frappe.whitelist()
def get_certification_details(course: str) -> dict:
	"""Everything the certification CTA and page need about one course.

	`title` and `evaluator` are served here because LMS Student has no read
	permission on LMS Course, so a client-side frappe.client.get_value for them
	fails for the learner the page exists for.
	"""
	# Unreachable while require_type_annotated_api_methods is on, since frappe
	# coerces the argument first. This is the guard for every other caller.
	if not isinstance(course, str):
		frappe.throw(_("course must be a string"))

	membership = None
	filters = {"course": course, "member": frappe.session.user}

	if frappe.db.exists("LMS Enrollment", filters):
		membership = frappe.db.get_value(
			"LMS Enrollment",
			filters,
			["name", "purchased_certificate"],
			as_dict=1,
		)

	# Same gate as get_course_details: an unenrolled, non-staff caller can only
	# see a published course, or they can enumerate titles that were never
	# meant to be visible. A course that doesn't exist isn't gated here.
	is_course_published = frappe.db.get_value("LMS Course", course, "published")
	course_exists = is_course_published is not None
	if course_exists and not is_course_published and not can_author_course(course) and not membership:
		frappe.throw(_("You do not have permission to view this course."), frappe.PermissionError)

	details = (
		frappe.db.get_value(
			"LMS Course",
			course,
			["title", "paid_certificate", "evaluation", "evaluator"],
			as_dict=1,
		)
		or frappe._dict()
	)
	certificate = get_latest_certificate(frappe.session.user, course)
	# A learner books once enrolled in an evaluated course, after buying the certificate if it is sold.
	can_book_evaluation = bool(
		membership
		and details.evaluation
		and (not details.paid_certificate or membership.purchased_certificate)
	)
	evaluator = details.evaluator if can_book_evaluation else None

	return {
		"title": details.title,
		"membership": membership,
		"paid_certificate": details.paid_certificate,
		"can_book_evaluation": can_book_evaluation,
		"has_evaluator": bool(evaluator),
		"evaluator": evaluator if evaluator == frappe.session.user else None,
		"certificate": certificate,
	}


MEMBER_PROFILE_FIELDS = ("first_name", "last_name", "username", "phone", "mobile_no", "location", "bio")


@frappe.whitelist(methods=["POST"])
def add_member(
	email: str,
	first_name: str | None = None,
	last_name: str | None = None,
	profile: dict | str | None = None,
) -> dict:
	"""Add a website user from the members screens. Moderators have no create on
	User, so this is the one way in, and it only ever makes a website user. The
	profile is saved in the same request, so a failed save adds nobody."""
	frappe.only_for("Moderator")
	# Lowercased as User emails are, so the duplicate check below matches them.
	email = (email or "").strip().lower()
	# validate_email_address returns every valid address it finds, joined by
	# commas, so a list of addresses would pass a plain truth check.
	if "," in email or frappe.utils.validate_email_address(email) != email:
		frappe.throw(_("Enter a valid email address."))
	if get_user_by_email(email):
		frappe.throw(_("{0} is already a member.").format(frappe.bold(email)), frappe.DuplicateEntryError)

	user = frappe.get_doc(
		{
			"doctype": "User",
			"email": email,
			"first_name": (first_name or "").strip() or None,
			"last_name": (last_name or "").strip() or None,
			"user_type": "Website User",
		}
	)
	set_member_profile(user, profile)
	# nosemgrep: lms-unjustified-ignore-permissions - Moderators add members here only; the user is always a website user
	user.insert(ignore_permissions=True)
	return {"name": user.name, "email": user.email, "full_name": user.full_name}


@frappe.whitelist(methods=["POST"])
def update_member(member: str, profile: dict | str) -> dict:
	"""Save the profile fields the members screen edits. Email, password and the
	rest of the account stay out of reach; roles go through save_role."""
	frappe.only_for("Moderator")
	if (
		not isinstance(member, str)
		or member in ("Administrator", "Guest")
		or not frappe.db.exists("User", member)
	):
		frappe.throw(_("Member {0} does not exist.").format(member), frappe.DoesNotExistError)
	check_can_manage_member(member)

	user = frappe.get_doc("User", member)
	set_member_profile(user, profile)
	# nosemgrep: lms-unjustified-ignore-permissions - Moderators edit only the profile fields above, never a System Manager's
	user.save(ignore_permissions=True)
	return {"name": user.name, "full_name": user.full_name}


def set_member_profile(user, profile: dict | str | None):
	"""Copy only the profile fields onto the user; the rest of the account stays as it is."""
	profile = frappe.parse_json(profile) or {}
	user.update({field: profile[field] for field in MEMBER_PROFILE_FIELDS if field in profile})
	user.bio = sanitize_rich_text(user.bio)


def check_can_manage_member(member: str):
	"""Only a System Manager changes or deletes a System Manager's account."""
	if is_site_administrator(member) and not is_site_administrator():
		frappe.throw(_("Only a System Manager can change this account."), frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
def save_role(user: str, role: str, value: int):
	frappe.only_for("Moderator")
	if not isinstance(user, str) or user in ("Administrator", "Guest") or not frappe.db.exists("User", user):
		frappe.throw(_("Member {0} does not exist.").format(user), frappe.DoesNotExistError)
	check_can_manage_member(user)
	if role not in LMS_ROLES:
		frappe.throw(_("You do not have permission to modify this role."), frappe.PermissionError)

	if role == "Batch Evaluator":
		return save_evaluator_role(user, value)

	if cint(value):
		if not frappe.db.exists("Has Role", {"parent": user, "role": role}):
			doc = frappe.new_doc("Has Role")
			doc.parent = user
			doc.parenttype = "User"
			doc.parentfield = "roles"
			doc.role = role
			doc.save(ignore_permissions=True)
	else:
		frappe.db.delete("Has Role", {"parent": user, "role": role})
	frappe.clear_cache(user=user)
	return True


def save_evaluator_role(user: str, value: int):
	frappe.only_for("Moderator")
	if cint(value):
		if not frappe.db.exists("Has Role", {"parent": user, "role": "Batch Evaluator"}):
			doc = frappe.new_doc("Has Role")
			doc.parent = user
			doc.parenttype = "User"
			doc.parentfield = "roles"
			doc.role = "Batch Evaluator"
			doc.save(ignore_permissions=True)
		if not frappe.db.exists("Course Evaluator", {"evaluator": user}):
			doc = frappe.new_doc("Course Evaluator")
			doc.evaluator = user
			frappe.db.savepoint("save_evaluator")
			try:
				# nosemgrep: lms-unjustified-ignore-permissions - Moderator-only (only_for above), and Moderators may create Course Evaluator
				doc.save(ignore_permissions=True)
			except frappe.DuplicateEntryError:
				# A concurrent request already created this evaluator; the primary key (autoname field:evaluator) guarantees uniqueness, so the row exists. Nothing more to do.
				frappe.db.rollback(save_point="save_evaluator")
	else:
		frappe.db.delete("Has Role", {"parent": user, "role": "Batch Evaluator"})
		if frappe.db.exists("Course Evaluator", {"evaluator": user}):
			frappe.db.delete("Course Evaluator", {"evaluator": user})
			forget_evaluator(user)
	frappe.clear_cache(user=user)
	return True


@frappe.whitelist(methods=["POST"])
def delete_member(user: str):
	frappe.only_for("Moderator")
	if not isinstance(user, str):
		frappe.throw(_("user must be a string"))
	if user in ("Administrator", "Guest", frappe.session.user):
		frappe.throw(_("This user cannot be deleted."), frappe.PermissionError)
	if not frappe.db.exists("User", user):
		frappe.throw(_("User {0} does not exist.").format(user))
	check_can_manage_member(user)
	frappe.delete_doc("User", user, ignore_permissions=True)
	frappe.clear_cache(user=user)
	return True


@frappe.whitelist(methods=["POST"])
def capture_user_persona(responses: str):
	frappe.only_for("System Manager")
	data = frappe.parse_json(responses)
	data = json.dumps(data)
	response = frappe.integrations.utils.make_post_request(
		"https://school.frappe.io/api/method/capture-persona",
		data={"response": data},
	)
	if response.get("message").get("name"):
		frappe.db.set_single_value("LMS Settings", "persona_captured", True)
	return response


@frappe.whitelist()
def get_meta_info(type: str, route: str):
	"""The meta tags of a course or batch page, for those who may edit them; [] for others,
	since a batch's Graders open its form too."""
	if not can_edit_meta_tags(type, route):
		return []

	if frappe.db.exists("Website Meta Tag", {"parent": f"{type}/{route}"}):
		meta_tags = frappe.get_all(
			"Website Meta Tag",
			{
				"parent": f"{type}/{route}",
			},
			["name", "key", "value"],
		)

		return meta_tags

	return []


@frappe.whitelist(methods=["POST"])
def update_meta_info(meta_type: str, route: str, meta_tags: list):
	frappe.only_for(["Course Creator", "Batch Evaluator", "Moderator"])
	if not isinstance(meta_type, str) or not isinstance(route, str):
		frappe.throw(_("Meta type and route must be strings."))
	validate_meta_data_permissions(meta_type, route)
	validate_meta_tags(meta_tags)

	parent_name = f"{meta_type}/{route}"
	for tag in meta_tags:
		existing_tag = frappe.db.exists(
			"Website Meta Tag",
			{
				"parent": parent_name,
				"parenttype": "Website Route Meta",
				"parentfield": "meta_tags",
				"key": tag["key"],
			},
		)
		if existing_tag:
			if not tag.get("value"):
				frappe.db.delete("Website Meta Tag", existing_tag)
				continue
			frappe.db.set_value("Website Meta Tag", existing_tag, "value", tag["value"])
		elif tag.get("value"):
			tag_properties = {
				"parent": parent_name,
				"parenttype": "Website Route Meta",
				"parentfield": "meta_tags",
				"key": tag["key"],
				"value": tag["value"],
			}

			parent_exists = frappe.db.exists("Website Route Meta", parent_name)
			if not parent_exists:
				create_meta(parent_name, tag_properties)
			else:
				create_meta_tag(tag_properties)


def validate_meta_tags(meta_tags: list):
	if not isinstance(meta_tags, list):
		frappe.throw(_("Meta tags should be a list."))
	for tag in meta_tags:
		if tag.get("value"):
			tag["value"] = frappe.utils.strip_html_tags(str(tag["value"]))


def create_meta(parent_name: str, tag_properties: dict):
	route_meta = frappe.new_doc("Website Route Meta")
	route_meta.update(
		{
			"__newname": parent_name,
		}
	)
	route_meta.append("meta_tags", tag_properties)
	# nosemgrep: lms-unjustified-ignore-permissions - only System Manager has DocPerms; caller can modify the course/batch
	route_meta.insert(ignore_permissions=True)


def create_meta_tag(tag_properties: dict):
	new_tag = frappe.new_doc("Website Meta Tag")
	new_tag.update(tag_properties)
	# nosemgrep: lms-unjustified-ignore-permissions - only System Manager has DocPerms; caller can modify the course/batch
	new_tag.insert(ignore_permissions=True)


def can_edit_meta_tags(meta_type: str, route: str) -> bool:
	if meta_type == "courses":
		return can_author_course(route)
	if meta_type == "batches":
		return can_instruct_batch(route)
	return False


def validate_meta_data_permissions(meta_type: str, route: str):
	if not can_edit_meta_tags(meta_type, route):
		frappe.throw(_("You do not have permission to update meta tags."))


def can_read_expected_output(doc) -> bool:
	return 1 in doc.get_permlevel_access("read")


def _redact_expected(case, author: bool) -> str | None:
	"""Withhold a hidden case's answer from a learner. Shared by both endpoints below."""
	if case.hidden and not author:
		return None
	return case.expected_output


@frappe.whitelist()
def get_programming_exercise(exercise: str) -> dict:
	"""Return an exercise with hidden cases' expected output blanked (not dropped, as
	`frappe.client.get` would), so the frontend can tell withheld from absent."""
	if not isinstance(exercise, str):
		frappe.throw(_("exercise must be a string"))

	doc = frappe.get_doc("LMS Programming Exercise", exercise)
	doc.check_permission("read")
	return _exercise_for_viewer(doc, can_read_expected_output(doc))


def _exercise_for_viewer(doc, author: bool) -> dict:
	return {
		"name": doc.name,
		"title": doc.title,
		"language": doc.language,
		"problem_statement": doc.problem_statement,
		"starter_code": doc.starter_code,
		"test_cases": [
			{
				"idx": case.idx,
				"input": case.input,
				"hidden": case.hidden,
				"expected_output": _redact_expected(case, author),
			}
			for case in doc.test_cases
		],
	}


@frappe.whitelist()
def evaluate_programming_exercise(exercise: str, outputs: list) -> list[dict]:
	"""Score a run server-side. The browser runs the code, so it holds each input,
	but it must never hold a hidden case's expected output."""
	refuse_paused_runs()
	if not isinstance(exercise, str):
		frappe.throw(_("exercise must be a string"))
	if not isinstance(outputs, list):
		frappe.throw(_("outputs must be a list"))

	doc = frappe.get_doc("LMS Programming Exercise", exercise)
	doc.check_permission("read")
	return _score_outputs(doc, outputs)


def _score_outputs(doc, outputs: list) -> list[dict]:
	if len(outputs) != len(doc.test_cases):
		frappe.throw(_("Expected {0} outputs, got {1}").format(len(doc.test_cases), len(outputs)))

	author = can_read_expected_output(doc)
	return [
		_score_test_case(case, produced, author)
		for case, produced in zip(doc.test_cases, outputs, strict=True)
	]


def _score_test_case(case, produced, author: bool) -> dict:
	output = cstr(produced).strip()
	expected = cstr(case.expected_output).strip()
	return {
		"idx": case.idx,
		"status": "Passed" if output == expected else "Failed",
		"hidden": case.hidden,
		"output": output,
		"expected_output": _redact_expected(case, author),
	}


@frappe.whitelist(methods=["POST"])
def create_programming_exercise_submission(exercise: str, submission: str, code: str):
	frappe.only_for(["Moderator", "Course Creator", "Batch Evaluator", "LMS Student"])
	refuse_paused_runs()
	if submission == "new":
		return make_new_exercise_submission(exercise, code)
	update_exercise_submission(submission, code)
	# The page takes the reply as the submission's name for its next save.
	return submission


def run_submitted_code(exercise: str, code: str) -> tuple[list[dict], str]:
	"""Run `code`, as the page ran it, against every test case on the code runner
	and score it. Nothing the browser reports about a run is trusted, so a learner
	cannot save a pass it did not earn, nor store a hidden case's answer in a row
	it can read back. Returns the scored rows and the code to store."""
	doc = frappe.get_doc("LMS Programming Exercise", exercise)
	doc.check_permission("read")

	outputs = run_test_cases(doc.language, code, doc.test_cases)
	scored = _score_outputs(doc, outputs)
	rows = [
		{
			"input": case.input,
			"output": row["output"],
			"expected_output": row["expected_output"],
			"status": row["status"],
		}
		for case, row in zip(doc.test_cases, scored, strict=True)
	]
	return rows, code_to_store(doc.language, doc.starter_code, code)


def make_new_exercise_submission(exercise: str, code: str):
	rows, stored_code = run_submitted_code(exercise, code)

	submission = frappe.new_doc("LMS Programming Exercise Submission")
	submission.exercise = exercise
	submission.member = frappe.session.user
	submission.code = stored_code
	# Nothing stripped: tells the page not to add the boilerplate back on load.
	submission.full_code = stored_code == code
	for row in rows:
		submission.append("test_cases", row)

	submission.status = get_exercise_status(rows)
	submission.flags.graded_on_server = True
	submission.insert()
	return submission.name


def update_exercise_submission(submission: str, code: str):
	member, exercise = frappe.db.get_value(
		"LMS Programming Exercise Submission", submission, ["member", "exercise"]
	) or (None, None)
	if member != frappe.session.user:
		frappe.throw(_("You do not have permission to update this submission."), frappe.PermissionError)

	# Run against the submission's own exercise, never one named in the request.
	rows, stored_code = run_submitted_code(exercise, code)
	update_test_cases(rows, submission)
	status = get_exercise_status(rows)
	frappe.db.set_value(
		"LMS Programming Exercise Submission",
		submission,
		{"status": status, "code": stored_code, "full_code": stored_code == code},
	)


def get_exercise_status(test_cases: list):
	if not test_cases:
		return "Failed"

	if all(row.get("status", "Failed") == "Passed" for row in test_cases):
		return "Passed"
	else:
		return "Failed"


def update_test_cases(test_cases: list, submission: str):
	frappe.db.delete("LMS Test Case Submission", {"parent": submission})
	for row in test_cases:
		test_case = frappe.new_doc("LMS Test Case Submission")
		test_case.update(
			{
				"parent": submission,
				"parenttype": "LMS Programming Exercise Submission",
				"parentfield": "test_cases",
				"input": row.get("input"),
				"output": row.get("output"),
				"expected_output": row.get("expected_output"),
				"status": row.get("status", "Failed"),
			}
		)
		test_case.insert()


@frappe.whitelist(methods=["POST"])
def track_video_watch_duration(lesson: str, videos: list):
	"""
	Track the watch duration of videos in a lesson.
	"""
	from lms.lms.permissions import can_access_lesson

	if not isinstance(lesson, str):
		frappe.throw(_("Lesson must be a string."))

	if not can_access_lesson(lesson):
		frappe.throw(_("You do not have access to this lesson."), frappe.PermissionError)

	if not isinstance(videos, list):
		videos = json.loads(videos)

	if len(videos) > MAX_VIDEOS:
		frappe.throw(_("Send at most {0} videos.").format(MAX_VIDEOS))

	lesson_text = get_lesson_text(lesson)
	for video in videos:
		if not is_in_lesson(video.get("source"), lesson_text):
			continue
		filters = {
			"lesson": lesson,
			"source": video.get("source"),
			"member": frappe.session.user,
		}
		existing_record = frappe.db.get_value(
			"LMS Video Watch Duration", filters, ["name", "watch_time"], as_dict=True
		)
		if existing_record and flt(existing_record.watch_time) < flt(video.get("watch_time")):
			frappe.db.set_value(
				"LMS Video Watch Duration",
				filters,
				"watch_time",
				video.get("watch_time"),
			)
		elif not existing_record:
			track_new_watch_time(lesson, video)


def track_new_watch_time(lesson: str, video: dict):
	doc = frappe.new_doc("LMS Video Watch Duration")
	doc.lesson = lesson
	doc.source = video.get("source")
	doc.watch_time = video.get("watch_time")
	doc.member = frappe.session.user
	doc.save()


@frappe.whitelist()
def get_course_progress_distribution(course: str):
	if not can_author_course(course):
		frappe.throw(
			_("You do not have permission to access this course's progress data."), frappe.PermissionError
		)

	all_progress = frappe.get_all(
		"LMS Enrollment",
		{
			"course": course,
		},
		pluck="progress",
	)

	average_progress = get_average_course_progress(all_progress)
	progress_distribution = get_progress_distribution(all_progress)

	return {
		"average_progress": average_progress,
		"progress_distribution": progress_distribution,
	}


def get_average_course_progress(progress_list: list):
	if not progress_list:
		return 0
	average_progress = sum(progress_list) / len(progress_list)
	return flt(average_progress, frappe.get_system_settings("float_precision") or 3)


def get_progress_distribution(progressList: list):
	distribution = [
		{
			"name": "Just Started (0-30%)",
			"value": len([p for p in progressList if 0 <= p < 30]),
		},
		{
			"name": "In Progress (30-60%)",
			"value": len([p for p in progressList if 30 <= p < 60]),
		},
		{
			"name": "Advanced (60-99%)",
			"value": len([p for p in progressList if 60 <= p < 100]),
		},
		{
			"name": "Completed (100%)",
			"value": len([p for p in progressList if p == 100]),
		},
	]

	return distribution


BUNDLED_PWA_ICONS = [
	{
		"src": f"/assets/lms/frontend/manifest/manifest-icon-{size}.maskable.png",
		"sizes": f"{size}x{size}",
		"type": "image/png",
		"purpose": "any",
	}
	for size in (192, 512)
]

# The smallest icon a browser accepts for installing a PWA.
MIN_PWA_ICON_SIZE = 192


def get_app_logo_icons() -> list[dict]:
	"""Website Settings' app_logo as the "any" icon, at the size read from the file. Only a
	square of at least MIN_PWA_ICON_SIZE: a wide wordmark or a favicon would be stretched
	or blurred, and it replaces both bundled icons."""
	logo = frappe.db.get_single_value("Website Settings", "app_logo")
	if not logo or not logo.startswith("/files/"):
		return []
	public_files = os.path.realpath(frappe.get_site_path("public", "files"))
	path = os.path.realpath(frappe.get_site_path("public", logo.lstrip("/")))
	if not path.startswith(public_files + os.sep):
		return []

	from PIL import Image

	try:
		with Image.open(path) as image:
			width, height = image.size
			mime = Image.MIME.get(image.format)
	except OSError:
		return []
	if width != height or width < MIN_PWA_ICON_SIZE or not mime:
		return []
	return [{"src": logo, "sizes": f"{width}x{height}", "type": mime, "purpose": "any"}]


# nosemgrep: security.guest-whitelisted-method - pre-existing grant; the manifest is public by design and reads only Website Settings branding. Flagged because semgrep ci re-scans the whole function when its body changes.
@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_pwa_manifest():
	"""Web app manifest for installing the LMS as a PWA."""
	title = frappe.db.get_single_value("Website Settings", "app_name") or "Frappe Learning"
	route = get_lms_route()

	# `display` was absent, so it defaulted to "browser" and the installed app
	# launched inside full browser chrome — the one thing installing is meant to
	# remove. Everything else here follows from actually being standalone: a
	# `scope` so in-app navigation stays in the app, a stable `id` so a changed
	# start_url is not treated as a different app, and colours so the OS paints
	# its own surfaces to match instead of flashing white.
	#
	# theme_color matches the light-mode `theme-color` meta in index.html. A
	# manifest carries a single value, so the light one wins here and the meta
	# tags keep handling the light/dark split.
	manifest = {
		"id": route,
		"name": title,
		"short_name": title,
		"description": "Easy to use, 100% open source Learning Management System",
		"start_url": route,
		"scope": route,
		"display": "standalone",
		"orientation": "portrait",
		"theme_color": "#FFFFFF",
		"background_color": "#FFFFFF",
		# Split by purpose rather than the previous combined "maskable any": a
		# maskable icon is drawn with its edges cropped to the platform's shape,
		# so reusing one image for both gives a clipped icon wherever the "any"
		# slot is used. banner_image is a wide banner, so it is never an icon.
		"icons": [
			*(get_app_logo_icons() or BUNDLED_PWA_ICONS),
			{
				"src": "/assets/lms/frontend/manifest/manifest-icon-512.maskable.png",
				"sizes": "512x512",
				"type": "image/png",
				"purpose": "maskable",
			},
		],
	}

	return Response(json.dumps(manifest), status=200, content_type="application/manifest+json")


@frappe.whitelist()
def get_profile_details(username: str):
	if not isinstance(username, str) or not username.strip():
		frappe.throw(_("Username is required."))
	username = username.strip()

	details = frappe.db.get_value(
		"User",
		{"username": username},
		[
			"first_name",
			"last_name",
			"full_name",
			"name",
			"username",
			"user_image",
			"bio",
			"headline",
			"language",
			"cover_image",
			"open_to",
			"linkedin",
			"github",
			"twitter",
		],
		as_dict=True,
	)
	# Every user created through the LMS picks up `LMS Student` from the
	# before_insert hook, but users made in Desk, by Data Import or by another
	# app do not. They must still be able to open their own profile. Viewing
	# anyone else's still requires an LMS role, and that refusal comes before
	# the not-found check so a caller without one can't use the difference
	# between the two errors to enumerate usernames.
	is_own_profile = bool(details) and details.name == frappe.session.user
	if not is_own_profile and not has_lms_role():
		frappe.throw(
			_("User does not have permission to access this user's profile details."), frappe.PermissionError
		)

	if not details:
		frappe.throw(_("User {0} not found").format(username), frappe.DoesNotExistError)

	roles = frappe.get_roles(details.name)
	if not is_own_profile and not has_moderator_role():
		roles = [role for role in roles if role in LMS_ROLES]
	details.roles = roles
	hide_user_emails([details], "name")
	return details


@frappe.whitelist()
def get_streak_info():
	all_dates = fetch_activity_dates(frappe.session.user)
	streak, longest_streak = calculate_streaks(all_dates)
	current_streak = calculate_current_streak(all_dates, streak)

	return {
		"current_streak": current_streak,
		"longest_streak": longest_streak,
	}


def fetch_activity_dates(user: str):
	doctypes = [
		"LMS Course Progress",
		"LMS Quiz Submission",
		"LMS Assignment Submission",
		"LMS Programming Exercise Submission",
	]

	all_dates = []
	for dt in doctypes:
		all_dates.extend(frappe.get_all(dt, {"member": user}, pluck="creation"))
	all_dates.extend(_ai_lesson_activity_dates(user))

	return sorted({d.date() if hasattr(d, "date") else d for d in all_dates})


def _ai_lesson_activity_dates(user: str) -> list:
	"""A lesson with Lumi or a role-play is a day of learning before the lesson is complete. One row
	stands for a lesson and is reused on a retry, so its last touch is the day that counts; the
	course authors' own student view is not learning."""
	from lms.lms.student_view import STAFF_MEMBER_TYPE

	staff = frappe.get_all("LMS Enrollment", {"member": user, "member_type": STAFF_MEMBER_TYPE}, pluck="name")
	filters = {"member": user}
	if staff:
		filters["enrollment"] = ["not in", staff]
	return frappe.get_all("LMS Lesson Evidence", filters, pluck="modified")


def calculate_streaks(all_dates: list):
	streak = 0
	longest_streak = 0
	prev_day = None

	for d in all_dates:
		if d.weekday() in (5, 6):
			continue

		if prev_day:
			expected = prev_day + timedelta(days=1)
			while expected.weekday() in (5, 6):
				expected += timedelta(days=1)

			streak = streak + 1 if d == expected else 1
		else:
			streak = 1

		longest_streak = max(longest_streak, streak)
		prev_day = d

	return streak, longest_streak


def calculate_current_streak(all_dates: list, streak: int):
	if not all_dates:
		return 0

	last_date = all_dates[-1]
	today = getdate()

	ref_day = today
	while ref_day.weekday() in (5, 6):
		ref_day -= timedelta(days=1)

	if last_date == ref_day or last_date == ref_day - timedelta(days=1):
		return streak
	return 0


def can_start_live_class(batch: str) -> bool:
	"""Who sees a class's start link: the staff the Start button is shown to."""
	from lms.lms.permissions import can_author_batch

	return can_author_batch(batch)


@frappe.whitelist()
def start_live_class(live_class: str):
	"""The batch page's Start button. A batch's instructors open their class here, as
	the start link is readable by role only, and a role spans every batch."""
	details = frappe.db.get_value(
		"LMS Live Class", live_class, ["batch_name", "start_url", "join_url"], as_dict=True
	)
	if not details or not can_start_live_class(details.batch_name):
		frappe.throw(_("You cannot start this live class."), frappe.PermissionError)

	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = details.start_url or details.join_url


@frappe.whitelist()
def get_live_class_start_url(live_class: str) -> str:
	"""The link start_live_class redirects to, for a caller that cannot follow a redirect."""
	details = frappe.db.get_value(
		"LMS Live Class", live_class, ["batch_name", "start_url", "join_url"], as_dict=True
	)
	if not details or not can_start_live_class(details.batch_name):
		frappe.throw(_("You cannot start this live class."), frappe.PermissionError)
	return details.start_url or details.join_url


@frappe.whitelist(methods=["POST"])
def add_students_to_batch(
	batch: str,
	members: list | str,
	payment_details: dict | str | None = None,
	linked_payments: dict | str | None = None,
	member_payment_details: dict | str | None = None,
) -> dict:
	"""Enroll each member in the batch; one who cannot be added is reported in `errors`. For a paid
	batch, `payment_details` records a received payment per member, `linked_payments` attaches
	existing ones and `member_payment_details` overrides payment values for named members."""
	if not isinstance(batch, str):
		frappe.throw(_("Invalid batch."))
	if not can_enroll_others("LMS Batch", batch):
		frappe.throw(_("You cannot enroll students in this batch."), frappe.PermissionError)
	if not frappe.db.exists("LMS Batch", batch):
		frappe.throw(_("Invalid batch."))
	if not isinstance(members, list | str):
		frappe.throw(_("Members must be a list of users."))
	if not all(
		isinstance(arg, dict | str | None)
		for arg in (payment_details, linked_payments, member_payment_details)
	):
		frappe.throw(_("Payment arguments must be JSON objects."))

	has_payments = payment_details is not None or linked_payments is not None
	if has_payments:
		if not can_record_payments("LMS Batch", batch):
			frappe.throw(_("You cannot record payments for this batch."), frappe.PermissionError)
		if get_paid_kind("LMS Batch", batch) != "batch":
			frappe.throw(_("Payments can only be recorded for a paid batch."))

	members = parse_members(members) if has_payments else parse_members(members, limit=None)
	details, linked, member_details = parse_payment_args(
		payment_details, linked_payments, member_payment_details, members
	)

	def enroll_one(member: str) -> str:
		user = require_user(member)
		member = user.name
		payment = resolve_payment(user, "LMS Batch", batch, False, details, linked, member_details)
		if has_payments and not payment:
			frappe.throw(
				_("No payment was given for {0}. Add a payment for this student.").format(user.full_name)
			)
		frappe.get_doc(
			{"doctype": "LMS Batch Enrollment", "batch": batch, "member": member, "payment": payment}
		).insert()
		return "added"

	outcomes, errors = enroll_each(members, enroll_one)
	return {"added": outcomes.get("added", []), "errors": errors}


@frappe.whitelist(methods=["POST"])
def enroll_students_in_course(
	course: str,
	members: list | str,
	purchased_certificate: bool = False,
	payment_details: dict | str | None = None,
	linked_payments: dict | str | None = None,
	member_payment_details: dict | str | None = None,
) -> dict:
	"""Enroll each member in the course; one who cannot be enrolled is reported in `errors`. With
	`purchased_certificate`, members already enrolled are upgraded to the certificate instead.
	`member_payment_details` overrides payment values and address for named members."""
	if not isinstance(course, str) or not frappe.db.exists("LMS Course", course):
		frappe.throw(_("Invalid course."))
	if not can_enroll_others("LMS Course", course):
		frappe.throw(_("You cannot enroll students in this course."), frappe.PermissionError)
	if not isinstance(purchased_certificate, bool | int) or purchased_certificate not in (0, 1):
		frappe.throw(_("Purchased certificate must be true or false."))
	if not isinstance(members, list | str):
		frappe.throw(_("Members must be a list of users."))
	if not all(
		isinstance(arg, dict | str | None)
		for arg in (payment_details, linked_payments, member_payment_details)
	):
		frappe.throw(_("Payment arguments must be JSON objects."))

	purchased_certificate = bool(purchased_certificate)
	kind = get_paid_kind("LMS Course", course, purchased_certificate)
	if purchased_certificate and kind == "course":
		frappe.throw(
			_(
				"The certificate cannot be bought separately on a paid course. Turn off the certificate switch and try again."
			)
		)
	has_payments = payment_details is not None or linked_payments is not None
	if has_payments:
		if not can_record_payments("LMS Course", course):
			frappe.throw(_("You cannot record payments for this course."), frappe.PermissionError)
		if kind is None:
			frappe.throw(_("Payments can only be recorded for a paid course or a purchased certificate."))

	members = parse_members(members)
	details, linked, member_details = parse_payment_args(
		payment_details, linked_payments, member_payment_details, members
	)
	for_certificate = kind == "certificate"

	def enroll_one(member: str) -> str:
		user = require_user(member)
		member = user.name
		# Same lock order as LMSEnrollment.validate_duplicate_enrollment: course first.
		frappe.db.get_value("LMS Course", course, "name", for_update=True)
		existing = frappe.db.get_value(
			"LMS Enrollment",
			{"course": course, "member": member},
			["name", "purchased_certificate"],
			as_dict=True,
			for_update=purchased_certificate,
		)
		if existing and purchased_certificate and existing.purchased_certificate:
			frappe.throw(_("Certificate already purchased by {0}.").format(user.full_name))

		payment = resolve_payment(
			user, "LMS Course", course, for_certificate, details, linked, member_details
		)
		if has_payments and not payment:
			frappe.throw(
				_("No payment was given for {0}. Add a payment for this student.").format(user.full_name)
			)

		if existing and purchased_certificate:
			enrollment = frappe.get_doc("LMS Enrollment", existing.name)
			enrollment.purchased_certificate = 1
			if payment:
				enrollment.payment = payment
			enrollment.save()
			return "upgraded"

		frappe.get_doc(
			{
				"doctype": "LMS Enrollment",
				"course": course,
				"member": member,
				"purchased_certificate": int(purchased_certificate),
				"payment": payment,
			}
		).insert()
		return "added"

	outcomes, errors = enroll_each(members, enroll_one)
	return {
		"added": outcomes.get("added", []),
		"upgraded": outcomes.get("upgraded", []),
		"errors": errors,
	}


@frappe.whitelist()
def get_bulk_enrollment_preview(
	doctype: str, docname: str, members: list | str, purchased_certificate: bool = False
) -> dict:
	"""What bulk-enrolling these members would do: a status per member, the seats left and the price."""
	if not isinstance(doctype, str) or not isinstance(docname, str):
		frappe.throw(_("Invalid course or batch."))
	require_enroll_target(doctype, docname)
	if not isinstance(members, list | str):
		frappe.throw(_("Members must be a list of users."))
	if not isinstance(purchased_certificate, bool | int) or purchased_certificate not in (0, 1):
		frappe.throw(_("Purchased certificate must be true or false."))
	return get_preview(doctype, docname, parse_members(members), bool(purchased_certificate))


@frappe.whitelist()
def search_users_to_enroll(
	enroll_doctype: str,
	enroll_docname: str,
	txt: str = "",
	include_enrolled: bool = False,
	page_length: int = 10,
	names: list | str | None = None,
) -> list[dict]:
	"""Enabled users matching `txt` who can be enrolled, or exactly `names` to label chips."""
	if not isinstance(enroll_doctype, str) or not isinstance(enroll_docname, str):
		frappe.throw(_("Invalid course or batch."))
	require_enroll_target(enroll_doctype, enroll_docname)
	if not isinstance(txt, str):
		frappe.throw(_("Search text must be text."))
	if not isinstance(include_enrolled, bool | int) or include_enrolled not in (0, 1):
		frappe.throw(_("Include enrolled must be true or false."))
	if isinstance(page_length, bool) or not isinstance(page_length, int | str):
		frappe.throw(_("Page length must be a number."))
	if not isinstance(names, list | str | None):
		frappe.throw(_("Names must be a list of users."))
	return search_users(
		enroll_doctype,
		enroll_docname,
		txt.strip(),
		bool(include_enrolled),
		max(cint(page_length), 1),
		parse_members(names, limit=None) if names is not None else None,
	)


@frappe.whitelist()
def get_my_live_classes():
	my_live_classes = []

	batches = frappe.get_all(
		"LMS Batch Enrollment",
		{
			"member": frappe.session.user,
		},
		order_by="creation desc",
		pluck="batch",
	)

	live_class_details = frappe.get_all(
		"LMS Live Class",
		filters={
			"date": [">=", getdate()],
			"batch_name": ["in", batches],
		},
		fields=[
			"name",
			"title",
			"description",
			"time",
			"date",
			"duration",
			"attendees",
			"start_url",
			"join_url",
			"owner",
			"batch_name",
		],
		limit=2,
		order_by="date",
	)

	if len(live_class_details):
		for live_class in live_class_details:
			# The start link opens the class as its host; learners join with join_url.
			if not can_start_live_class(live_class.batch_name):
				live_class.start_url = None

			my_live_classes.append(live_class)

	return hide_user_emails(my_live_classes, "owner")


@frappe.whitelist()
def get_created_courses(start: int = 0, limit_page_length: int | str = None):
	"""Courses the user instructs, newest published first. A Moderator who instructs none gets
	every course. Three at a time unless `limit_page_length` asks for more."""
	created_courses = []
	roles = frappe.get_roles()

	CourseInstructor = frappe.qb.DocType("Course Instructor")
	Course = frappe.qb.DocType("LMS Course")

	base_query = (
		frappe.qb.from_(CourseInstructor)
		.join(Course)
		.on(CourseInstructor.parent == Course.name)
		.select(Course.name)
		.distinct()
		.where(CourseInstructor.parenttype == "LMS Course")
		.orderby(Course.published_on, order=frappe.qb.desc)
		.orderby(Course.name)
		.limit(resolve_page_length(limit_page_length, default=3))
		.offset(cint(start))
	)

	instructs_any = frappe.db.exists(
		"Course Instructor", {"parenttype": "LMS Course", "instructor": frappe.session.user}
	)
	if instructs_any or "Moderator" not in roles:
		base_query = base_query.where(CourseInstructor.instructor == frappe.session.user)
	results = base_query.run(as_dict=True)

	courses = [row["name"] for row in results]
	for course in courses:
		course_details = get_course_details(course)
		created_courses.append(course_details)

	return created_courses


@frappe.whitelist()
def get_course_to_continue():
	"""The unpublished course the caller edited last, with the steps left before it can
	be published. None once the site has a published course of its own, since the panel
	exists to get the first course out; the demo course does not count. Only the
	course's instructors see it, so the draft is always the caller's own work."""
	if site_has_published_course():
		# The panel stops asking once the site is past its first course.
		return {"done": True}

	draft = last_edited_draft(frappe.session.user)
	if not draft:
		return None

	lesson = last_edited_lesson(draft.name)
	return {
		"course": draft.name,
		"title": draft.title,
		"last_edited": draft.last_edit,
		"lesson": lesson.name if lesson else None,
		"steps": continue_steps(draft.name),
	}


def site_has_published_course() -> bool:
	from lms.lms.telemetry import own_courses

	return bool(frappe.db.exists("LMS Course", {"published": 1, **own_courses()}))


def last_edited_draft(user: str):
	"""The draft `user` instructs whose course, chapters or lessons changed most recently,
	with that moment as `last_edit`.

	Editing a lesson does not touch the course document, so the course's own
	`modified` alone would point at the wrong draft."""
	from lms.lms.telemetry import demo_course

	drafts = frappe.get_all(
		"LMS Course",
		filters=[
			["published", "=", 0],
			["name", "!=", demo_course() or ""],
			["Course Instructor", "instructor", "=", user],
		],
		fields=["name", "title", "modified"],
		distinct=True,
	)
	if not drafts:
		return None

	by_name = {}
	for draft in drafts:
		draft.last_edit = draft.modified
		by_name[draft.name] = draft
	for doctype in ("Course Chapter", "Course Lesson"):
		for row in latest_change_per_course(doctype, list(by_name)):
			draft = by_name[row.course]
			draft.last_edit = max(draft.last_edit, row.modified)

	return max(drafts, key=lambda draft: draft.last_edit)


def latest_change_per_course(doctype: str, courses: list) -> list:
	from frappe.query_builder.functions import Max

	Table = frappe.qb.DocType(doctype)
	return (
		frappe.qb.from_(Table)
		.select(Table.course, Max(Table.modified).as_("modified"))
		.where(Table.course.isin(courses))
		.groupby(Table.course)
	).run(as_dict=True)


def last_edited_lesson(course: str):
	rows = frappe.get_all(
		"Course Lesson",
		filters={"course": course},
		fields=["name", "modified"],
		order_by="modified desc",
		limit=1,
	)
	return rows[0] if rows else None


def continue_steps(course: str) -> list:
	"""The mandatory steps between a new course and a published one. Title, description
	and instructors are required at creation, so they are never open."""
	has_chapter = bool(frappe.db.exists("Chapter Reference", {"parent": course}))
	return [
		{"name": "chapter", "done": has_chapter},
		{"name": "lesson", "done": has_chapter and has_lesson_with_content(course)},
		{"name": "publish", "done": False},
	]


def has_lesson_with_content(course: str) -> bool:
	"""A lesson counts once it carries something a learner can open: editor blocks,
	a video, a quiz, a SCORM package, or legacy markdown."""
	lessons = frappe.get_all(
		"Course Lesson",
		filters={"course": course},
		fields=["body", "content", "youtube", "quiz_id", "is_scorm_package"],
	)
	for lesson in lessons:
		if lesson.youtube or lesson.quiz_id or lesson.is_scorm_package:
			return True
		if strip_html(lesson.body or "").strip():
			return True
		if any(block_has_data(block) for block in get_editorjs_blocks(lesson.content)):
			return True
	return False


def block_has_data(block: dict) -> bool:
	return any(value for value in (block.get("data") or {}).values())


@frappe.whitelist()
def get_created_batches(start: int = 0, limit_page_length: int | str = None, upcoming: bool = True):
	"""Batches the user instructs. Upcoming ones, soonest first, unless `upcoming` is 0. Four at a
	time unless `limit_page_length` asks for more."""
	created_batches = []

	CourseInstructor = frappe.qb.DocType("Course Instructor")
	Batch = frappe.qb.DocType("LMS Batch")

	query = (
		frappe.qb.from_(CourseInstructor)
		.join(Batch)
		.on(CourseInstructor.parent == Batch.name)
		.select(Batch.name)
		.distinct()
		.where(CourseInstructor.instructor == frappe.session.user)
		.where(CourseInstructor.parenttype == "LMS Batch")
		.orderby(Batch.start_date, order=frappe.qb.asc if cint(upcoming) else frappe.qb.desc)
		.orderby(Batch.name)
		.limit(resolve_page_length(limit_page_length, default=4))
		.offset(cint(start))
	)
	if cint(upcoming):
		query = query.where(Batch.start_date >= getdate())

	results = query.run(as_dict=True)
	batches = [row["name"] for row in results]

	for batch in batches:
		batch_details = get_batch_details(batch)
		created_batches.append(batch_details)

	return created_batches


@frappe.whitelist()
def get_admin_live_classes(start: int = 0, limit_page_length: int | str = None):
	"""Upcoming live classes in batches the user instructs, soonest first. Four at a time unless
	`limit_page_length` asks for more."""
	CourseInstructor = frappe.qb.DocType("Course Instructor")
	LMSLiveClass = frappe.qb.DocType("LMS Live Class")

	query = (
		frappe.qb.from_(CourseInstructor)
		.join(LMSLiveClass)
		.on(CourseInstructor.parent == LMSLiveClass.batch_name)
		.select(
			LMSLiveClass.name,
			LMSLiveClass.title,
			LMSLiveClass.description,
			LMSLiveClass.time,
			LMSLiveClass.date,
			LMSLiveClass.duration,
			LMSLiveClass.attendees,
			LMSLiveClass.start_url,
			LMSLiveClass.join_url,
			LMSLiveClass.owner,
			LMSLiveClass.batch_name,
			LMSLiveClass.timezone,
			LMSLiveClass.conferencing_provider,
		)
		.where(CourseInstructor.instructor == frappe.session.user)
		.where(CourseInstructor.parenttype == "LMS Batch")
		.where(LMSLiveClass.date >= getdate())
		.orderby(LMSLiveClass.date, order=frappe.qb.asc)
		.orderby(LMSLiveClass.name)
		.limit(resolve_page_length(limit_page_length, default=4))
		.offset(cint(start))
	)
	return hide_user_emails(query.run(as_dict=True), "owner")


@frappe.whitelist()
def get_admin_evals(start: int = 0, limit_page_length: int | str = None):
	"""The user's upcoming evaluations, soonest first. Four at a time unless `limit_page_length`
	asks for more."""
	evals = frappe.get_all(
		"LMS Certificate Request",
		{
			"evaluator": frappe.session.user,
			"date": [">=", getdate()],
			"status": "Upcoming",
		},
		[
			"name",
			"date",
			"start_time",
			"timezone",
			"course",
			"evaluator",
			"google_meet_link",
			"member",
			"member_name",
		],
		start=cint(start),
		limit=resolve_page_length(limit_page_length, default=4),
		order_by="date asc, start_time asc, name asc",
	)

	for evaluation in evals:
		evaluation.course_title = frappe.db.get_value("LMS Course", evaluation.course, "title")

	return hide_user_emails(evals, "member")


@frappe.whitelist()
def get_my_courses():
	my_courses = []
	courses = get_my_latest_courses()

	if not len(courses):
		courses = get_featured_home_courses()

	if not len(courses):
		courses = get_popular_courses()

	for course in courses:
		my_courses.append(get_course_details(course))

	return my_courses


def get_my_latest_courses():
	return frappe.get_all(
		"LMS Enrollment",
		{
			"member": frappe.session.user,
		},
		order_by="modified desc",
		limit=3,
		pluck="course",
	)


def get_featured_home_courses():
	return frappe.get_all(
		"LMS Course",
		{"published": 1, "featured": 1},
		order_by="published_on desc",
		limit=3,
		pluck="name",
	)


def get_popular_courses():
	return frappe.get_all(
		"LMS Course",
		{
			"published": 1,
		},
		order_by="enrollments desc",
		limit=3,
		pluck="name",
	)


@frappe.whitelist()
def get_my_batches():
	my_batches = []
	batches = get_my_latest_batches()
	progress = get_batch_progress(batches)

	if not len(batches):
		batches = get_upcoming_batches()

	for batch in batches:
		batch_details = get_batch_details(batch)
		if batch_details:
			batch_progress = progress.get(batch, {})
			batch_details.progress = batch_progress.get("progress")
			batch_details.progress_breakdown = batch_progress.get("breakdown")
			my_batches.append(batch_details)

	return my_batches


def get_batch_progress(batches: list) -> dict:
	"""The session user's progress in each batch, with a breakdown per part.

	The parts are the batch's courses and, when their attendance is tracked, its
	live classes. The batch progress is the share of all items across the parts
	(outline lessons and live classes) that the user finished, so a long course
	weighs more than a short one.
	"""
	if not batches:
		return {}

	total, finished, breakdown = Counter(), Counter(), defaultdict(list)
	for batch, title, part_finished, part_total in [
		*get_batch_course_parts(batches),
		*get_batch_live_class_parts(batches),
	]:
		total[batch] += part_total
		finished[batch] += part_finished
		breakdown[batch].append({"title": title, "progress": flt(part_finished / part_total * 100, 2)})

	return {
		batch: {"progress": flt(finished[batch] / total[batch] * 100, 2), "breakdown": breakdown[batch]}
		for batch in total
	}


def get_batch_course_parts(batches: list) -> list:
	"""(batch, course title, lessons completed, lessons) for each batch course with an outline."""
	batch_courses = frappe.get_all(
		"Batch Course",
		{"parent": ("in", batches), "parenttype": "LMS Batch"},
		["parent", "course"],
		order_by="idx",
	)
	courses = list({row.course for row in batch_courses})
	if not courses:
		return []

	chapter = frappe.qb.DocType("Chapter Reference")
	lesson = frappe.qb.DocType("Lesson Reference")
	outline = (
		frappe.qb.from_(chapter)
		.join(lesson)
		.on(lesson.parent == chapter.chapter)
		.where(chapter.parent.isin(courses))
		.select(chapter.parent, lesson.lesson)
	).run()
	completed = frappe.get_all(
		"LMS Course Progress",
		{"member": frappe.session.user, "status": "Complete", "course": ("in", courses)},
		["course", "lesson"],
		as_list=True,
	)
	titles = dict(frappe.get_all("LMS Course", {"name": ("in", courses)}, ["name", "title"], as_list=True))

	lessons, done = defaultdict(set), defaultdict(set)
	for course, name in outline:
		lessons[course].add(name)
	for course, name in completed:
		done[course].add(name)

	return [
		(
			row.parent,
			titles.get(row.course),
			len(lessons[row.course] & done[row.course]),
			len(lessons[row.course]),
		)
		for row in batch_courses
		if lessons[row.course]
	]


def get_batch_live_class_parts(batches: list) -> list:
	"""(batch, "Live Classes", classes attended, classes) for each batch with tracked attendance.

	Only classes whose attendance was synced count: Google Meet classes and classes
	that have not happened yet carry no attendance, so the learner could not finish them.
	"""
	live_classes = frappe.get_all(
		"LMS Live Class",
		{"batch_name": ("in", batches), "attendees": (">", 0)},
		["name", "batch_name"],
	)
	if not live_classes:
		return []

	attended = set(
		frappe.get_all(
			"LMS Live Class Participant",
			{"member": frappe.session.user, "live_class": ("in", [row.name for row in live_classes])},
			pluck="live_class",
		)
	)

	classes, present = Counter(), Counter()
	for row in live_classes:
		classes[row.batch_name] += 1
		present[row.batch_name] += row.name in attended
	return [(batch, _("Live Classes"), present[batch], classes[batch]) for batch in classes]


def get_my_latest_batches():
	return frappe.get_all(
		"LMS Batch Enrollment",
		{
			"member": frappe.session.user,
		},
		order_by="creation desc",
		limit=4,
		pluck="batch",
	)


def get_upcoming_batches():
	return frappe.get_all(
		"LMS Batch",
		{
			"published": 1,
			"start_date": [">=", getdate()],
		},
		order_by="start_date asc",
		limit=4,
		pluck="name",
	)


@frappe.whitelist(methods=["POST"])
def delete_programming_exercise(exercise: str):
	frappe.has_permission("LMS Programming Exercise", "delete", doc=exercise, throw=True)
	# The rows link to the exercise, so they go first. The exercise's authors may
	# clear every learner's row under it; the hook on each row agrees.
	submissions = frappe.get_all("LMS Programming Exercise Submission", {"exercise": exercise}, pluck="name")
	for submission in submissions:
		frappe.delete_doc("LMS Programming Exercise Submission", submission)
	frappe.delete_doc("LMS Programming Exercise", exercise)


@frappe.whitelist()
def get_lesson_completion_stats(course: str):
	if not can_author_course(course):
		frappe.throw(
			_("You do not have permission to access lesson completion stats."), frappe.PermissionError
		)

	CourseProgress = frappe.qb.DocType("LMS Course Progress")
	LessonReference = frappe.qb.DocType("Lesson Reference")
	ChapterReference = frappe.qb.DocType("Chapter Reference")
	Lesson = frappe.qb.DocType("Course Lesson")

	rows = (
		frappe.qb.from_(LessonReference)
		.join(ChapterReference)
		.on(LessonReference.parent == ChapterReference.chapter)
		.join(Lesson)
		.on(LessonReference.lesson == Lesson.name)
		.left_join(CourseProgress)
		.on(
			(CourseProgress.lesson == LessonReference.lesson)
			& (CourseProgress.course == course)
			& (CourseProgress.status == "Complete")
		)
		.select(
			LessonReference.idx,
			ChapterReference.idx.as_("chapter_idx"),
			CourseProgress.lesson,
			Lesson.title,
			Lesson.name.as_("lesson_name"),
			fn.Count(CourseProgress.name).as_("completion_count"),
		)
		.where(ChapterReference.parent == course)
		.groupby(LessonReference.lesson)
		.orderby(ChapterReference.idx, LessonReference.idx)
		.run(as_dict=True)
	)

	watch_seconds = _average_watch_seconds(course)
	for row in rows:
		row.watch_seconds = watch_seconds.get(row.lesson_name)
	return rows


def _average_watch_seconds(course: str) -> dict:
	"""Seconds of video a student who watched the lesson watched in it, on average.

	A lesson can hold several videos, so each student's time is summed first."""
	Watch = frappe.qb.DocType("LMS Video Watch Duration")
	per_member = (
		frappe.qb.from_(Watch)
		.select(
			Watch.lesson,
			fn.Sum(Cast_(Watch.watch_time, "DECIMAL(12,2)")).as_("seconds"),
		)
		.where(Watch.course == course)
		.groupby(Watch.lesson, Watch.member)
		.as_("per_member")
	)
	return {
		lesson: round(flt(seconds))
		for lesson, seconds in frappe.qb.from_(per_member)
		.select(per_member.lesson, fn.Avg(per_member.seconds))
		.groupby(per_member.lesson)
		.run()
	}


@frappe.whitelist()
def get_course_assessment_progress(course: str, member: str):
	# The member must be this course's student: the course's assessments may be
	# placed in other courses too, and their students' work is not this course's.
	if not can_author_course(course) or not frappe.db.exists(
		"LMS Enrollment", {"course": course, "member": member}
	):
		frappe.throw(
			_("You do not have permission to access this course's assessment data."), frappe.PermissionError
		)

	quizzes = get_course_quiz_progress(course, member)
	assignments = get_course_assignment_progress(course, member)
	programming_exercises = get_course_programming_exercise_progress(course, member)

	return {
		"quizzes": quizzes,
		"assignments": assignments,
		"exercises": programming_exercises,
	}


def get_course_quiz_progress(course: str, member: str):
	quizzes = get_assessment_from_lesson(course, "quiz")
	attempts = []

	for quiz in quizzes:
		submissions = frappe.get_all(
			"LMS Quiz Submission",
			{
				"quiz": quiz,
				"member": member,
			},
			["name", "score", "percentage", "quiz", "quiz_title"],
			order_by="creation desc",
			limit=1,
		)
		if len(submissions):
			attempts.append(submissions[0])
		else:
			attempts.append(
				{
					"quiz": quiz,
					"quiz_title": frappe.db.get_value("LMS Quiz", quiz, "title"),
					"score": 0,
					"percentage": 0,
				}
			)

	return attempts


def get_course_assignment_progress(course: str, member: str):
	assignments = get_assessment_from_lesson(course, "assignment")
	submissions = []

	for assignment in assignments:
		assignment_subs = frappe.get_all(
			"LMS Assignment Submission",
			{
				"assignment": assignment,
				"member": member,
			},
			["name", "status", "assignment", "assignment_title"],
			order_by="creation desc",
			limit=1,
		)
		if len(assignment_subs):
			submissions.append(assignment_subs[0])
		else:
			submissions.append(
				{
					"assignment": assignment,
					"assignment_title": frappe.db.get_value("LMS Assignment", assignment, "title"),
					"status": "Not Submitted",
				}
			)

	return submissions


def get_course_programming_exercise_progress(course: str, member: str):
	exercises = get_assessment_from_lesson(course, "program")
	latest = _latest_exercise_submissions(exercises, member)
	submissions = []

	for exercise in exercises:
		if exercise in latest:
			submissions.append(latest[exercise])
		else:
			submissions.append(
				{
					"exercise": exercise,
					"exercise_title": frappe.db.get_value("LMS Programming Exercise", exercise, "title"),
					"status": "Not Attempted",
				}
			)

	return submissions


def get_assessment_from_lesson(course: str, assessment_type: str):
	assessments = []
	lessons = frappe.get_all("Course Lesson", {"course": course}, ["name", "title", "content"])

	for lesson in lessons:
		if lesson.content:
			for block in get_editorjs_blocks(lesson.content):
				if block.get("type") == assessment_type:
					data_field = "exercise" if assessment_type == "program" else assessment_type
					assessment_name = (block.get("data") or {}).get(data_field)
					assessments.append(assessment_name)

	return assessments


@frappe.whitelist()
def get_badges(member: str):
	"""`member` is a User name or a username: profile pages only know the username."""
	if not has_lms_role():
		frappe.throw(_("You do not have permission to access badges."), frappe.PermissionError)
	if not isinstance(member, str):
		frappe.throw(_("Member must be a string."))

	member = resolve_user(member)
	if not member:
		return []

	badges = frappe.get_all(
		"LMS Badge Assignment",
		{"member": member},
		["name", "member", "badge", "badge_image", "badge_description", "issued_on"],
	)

	return hide_user_emails(badges, "member")


@frappe.whitelist()
def get_user_certificates(username: str) -> list:
	"""A profile's certificates, looked up by username so the page needs no email."""
	if not isinstance(username, str):
		frappe.throw(_("Username must be a string."))

	member = frappe.db.get_value("User", {"username": username}, "name")
	if not member:
		return []

	certificates = frappe.get_all(
		"LMS Certificate",
		filters={"member": member},
		fields=["name", "course_title", "batch_title", "issue_date", "template", "published"],
	)
	return [
		row
		for row in certificates
		if row.pop("published") or frappe.has_permission("LMS Certificate", "read", doc=row.name)
	]


@frappe.whitelist(methods=["POST"])
def clear_demo_data():
	frappe.only_for("Moderator")
	from lms.demo.demo_data import clear_demo_data as clear

	clear()


@frappe.whitelist()
def search_users_by_role(
	txt: str = "",
	roles: str | list | None = None,
	page_length: int = 10,
	names: str | list | None = None,
):
	"""Returns users with `roles` in search_link format. `names` skips the txt match and returns those users directly."""
	frappe.only_for(["Moderator", "Course Creator", "Batch Evaluator"])
	if not roles:
		return []

	if isinstance(roles, str):
		roles = json.loads(roles)

	if isinstance(names, str):
		names = json.loads(names)

	invalid_roles = set(roles) - set(LMS_ROLES)
	if invalid_roles:
		frappe.throw(_("Cannot search for roles: {0}").format(", ".join(invalid_roles)))

	users_with_roles = frappe.get_all(
		"Has Role",
		filters={"role": ["in", roles], "parenttype": "User"},
		pluck="parent",
		distinct=True,
	)

	if not users_with_roles:
		return []

	filters = [
		["name", "in", users_with_roles],
		["name", "not in", ["Administrator", "Guest"]],
		["enabled", "=", 1],
	]
	or_filters = None
	limit = cint(page_length)
	if names:
		filters.append(["name", "in", names])
		limit = len(names)
	else:
		or_filters = [
			["full_name", "like", f"%{txt}%"],
			["email", "like", f"%{txt}%"],
		]

	results = frappe.get_all(
		"User",
		filters=filters,
		or_filters=or_filters,
		fields=["name", "full_name", "user_image"],
		limit_page_length=limit,
		order_by="full_name asc",
	)

	return [
		{
			"value": r.name,
			"description": r.full_name or r.name,
			"label": r.full_name or r.name,
			"user_image": r.user_image,
		}
		for r in results
	]


@frappe.whitelist()
def get_assessment_authors(doctype: str, name: str) -> dict:
	"""The authors of one assessment with their names and avatars, and whether the
	caller may change them. Staff reach only: an enrolled learner gets nothing."""
	if not isinstance(doctype, str) or doctype not in ASSESSMENT_DOCTYPES:
		frappe.throw(_("Invalid assessment type"))
	if not isinstance(name, str) or not name:
		frappe.throw(_("Invalid assessment"))
	if not can_administer_assessment(doctype, name):
		frappe.throw(_("You do not have permission to view this assessment"), frappe.PermissionError)

	authors = stored_authors(doctype, name) or [frappe.db.get_value(doctype, name, "owner")]
	return {"authors": _author_rows(authors), "can_edit": can_author_assessment(doctype, name)}


def _author_rows(authors: list[str]) -> list[dict]:
	"""Read through get_all so a reviewer needs no User read."""
	fields = ["name", "full_name", "user_image"]
	users = {user.name: user for user in frappe.get_all("User", {"name": ("in", authors)}, fields)}
	return [
		users.get(author) or {"name": author, "full_name": author, "user_image": None} for author in authors
	]


@frappe.whitelist(methods=["POST"])
def export_course_as_zip(course_name: str):
	if not can_author_course(course_name):
		frappe.throw(_("You do not have permission to export this course."), frappe.PermissionError)

	export_course_zip(course_name)


# POST only: frappe rolls back a GET request, and the rollback deletes the new File and its ZIP.
@frappe.whitelist(methods=["POST"])
def export_course_as_file(course_name: str) -> str:
	"""Export the course as a ZIP kept as a private File, and return its file_url, for a caller that
	cannot take a download. The File is attached to nothing, so only the exporter can open it."""
	if not can_author_course(course_name):
		frappe.throw(_("You do not have permission to export this course."), frappe.PermissionError)

	return export_course_zip(course_name, as_file=True)


@frappe.whitelist(methods=["POST"])
# About 5 GB an hour in 25 MB chunks, so several 1 GB packages fit in one go.
@rate_limit(limit=200, seconds=60 * 60, user_based=True)
def upload_zip():
	"""Save a course archive or a SCORM package as a private File of the caller's.

	upload_file refuses a ZIP from anyone without desk access, which is every LMS
	role, so the people who build courses could not upload either. Once
	frappe/lms#3557 gives LMS roles desk access, upload_file takes a ZIP and this can go.

	Takes chunks like lms.lms.uploads.upload_file. Every chunk but the last returns None."""
	frappe.only_for(["Moderator", "Course Creator"])
	upload = frappe.request.files.get("file")
	if not upload or not (upload.filename or "").lower().endswith(".zip"):
		frappe.throw(_("Please upload a ZIP file."))

	content = get_upload_content(upload)
	if content is None:
		return None

	if not zipfile.is_zipfile(io.BytesIO(content)):
		frappe.throw(_("This file is not a valid ZIP archive."))

	# Inserted under the caller's own File permissions; File applies the size limit.
	file = frappe.get_doc(
		{"doctype": "File", "file_name": upload.filename, "is_private": 1, "content": content}
	).insert()
	return file.as_dict()


@frappe.whitelist(methods=["POST"])
def import_course_from_zip(zip_file_path: str):
	"""`zip_file_path` is the file_url of a ZIP the caller uploaded, or may otherwise read."""
	frappe.only_for(["Moderator", "Course Creator"])
	zip_path = get_uploaded_zip_path(zip_file_path)
	return import_course_zip(os.path.relpath(zip_path, frappe.get_site_path()))


@frappe.whitelist(methods=["POST"])
def delete_category(category: str):
	"""Unlink a category from every course and batch, then delete it.

	LMS Course.category and LMS Batch.category are Link fields, so Frappe
	refuses to delete a category that is still in use. Clearing the references
	first keeps the two steps in one transaction.
	"""
	frappe.only_for("Moderator")

	if not category or not isinstance(category, str):
		frappe.throw(_("Category is required."))

	if not frappe.db.exists("LMS Category", category):
		frappe.throw(_("Category {0} does not exist.").format(category))

	unlinked = {}
	for doctype in ("LMS Course", "LMS Batch"):
		names = frappe.get_all(doctype, filters={"category": category}, pluck="name")
		for name in names:
			frappe.db.set_value(doctype, name, "category", None)
		unlinked[doctype] = len(names)

	frappe.delete_doc("LMS Category", category)
	return unlinked


@frappe.whitelist()
def get_system_preferences():
	from frappe.core.doctype.user.user import get_timezones

	return {
		"language": frappe.db.get_single_value("System Settings", "language"),
		"time_zone": frappe.db.get_single_value("System Settings", "time_zone"),
		"timezones": get_timezones().get("timezones", []),
	}


@frappe.whitelist(methods=["POST"])
def set_system_preferences(language: str = None, time_zone: str = None):
	from frappe.core.doctype.user.user import get_timezones

	frappe.only_for("System Manager")

	if language:
		if not frappe.db.exists("Language", language):
			frappe.throw(_("{0} is not a valid language").format(language))
		frappe.db.set_single_value("System Settings", "language", language)

	if time_zone:
		if time_zone not in get_timezones().get("timezones", []):
			frappe.throw(_("{0} is not a valid timezone").format(time_zone))
		frappe.db.set_single_value("System Settings", "time_zone", time_zone)

	frappe.clear_cache()
