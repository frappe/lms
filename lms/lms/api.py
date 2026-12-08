"""API methods for the LMS."""

import hashlib
import io
import json
import os
import zipfile
from pathlib import Path

import frappe
from frappe import _
from frappe.core.api.file import get_max_file_size
from frappe.core.doctype.file.exceptions import MaxFileSizeReachedError
from frappe.email.email_body import get_message_id
from frappe.integrations.frappe_providers.frappecloud_billing import (
	current_site_info,
	is_fc_site,
)
from frappe.query_builder.functions import Cast_
from frappe.rate_limiter import rate_limit
from frappe.utils import (
	cint,
	flt,
	get_email_address,
	get_files_path,
	get_formatted_email,
	get_fullname,
	get_string_between,
)
from frappe.utils.response import Response
from pypika import functions as fn

from lms.lms.access.assessment import ASSESSMENT_DOCTYPES, can_administer_assessment, can_author_assessment
from lms.lms.access.authored import stored_authors
from lms.lms.access.batch import can_author_batch, can_instruct_batch
from lms.lms.access.course import can_author_course
from lms.lms.access.sharing import AssessmentAccess, get_access, set_access
from lms.lms.bulk_enrollment import (
	can_enroll_others,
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
from lms.lms.course_import_export import (
	export_course_zip,
	get_uploaded_zip_path,
	import_course_zip,
)
from lms.lms.doctype.lms_certificate.lms_certificate import get_latest_certificate
from lms.lms.learner_access import get_readable_list
from lms.lms.roles import (
	LMS_ROLES,
	MODERATOR_ROLES,
	STAFF_ROLES,
	Member,
	Role,
	get_email_addresses,
)
from lms.lms.student_view import batch_learners
from lms.lms.utils import (
	attach_file_to_doc,
	get_evaluator_by_username,
	get_field_meta,
	get_lms_route,
	has_message,
	hide_user_emails,
	prepare_inline_images,
	require_existing,
)


@frappe.whitelist(methods=["POST"])
def hide_profile_nudge():
	"""Stop showing the "Complete your profile" card to the caller."""
	if frappe.session.user == "Guest":
		return
	frappe.defaults.set_user_default("lms_hide_profile_nudge", 1)


@frappe.whitelist(methods=["GET"])
def get_user_info() -> frappe._dict | None:
	"""The signed-in user's profile and what LMS lets them do; None for guests."""
	if frappe.session.user == "Guest":
		return None

	user = frappe._dict(
		frappe.db.get_value(
			"User",
			frappe.session.user,
			[
				"name",
				"email",
				"enabled",
				"user_image",
				"full_name",
				"username",
				"bio",
				"headline",
				"last_login",
			],
			as_dict=True,
		)
	)
	member = Member(user.name)
	user.roles = sorted(member.roles)
	user.is_instructor = member.is_course_creator
	user.is_moderator = member.is_moderator
	user.is_evaluator = member.is_evaluator
	user.is_student = not (member.is_course_creator or member.is_moderator or member.is_evaluator)
	user.is_system_manager = member.is_site_administrator
	user.is_learner_only = member.is_learner_only
	user.hide_profile_nudge = cint(frappe.defaults.get_user_default("lms_hide_profile_nudge"))
	user.is_fc_site = is_fc_site()
	# Someone signed in without an LMS role is treated as a guest.
	user.has_lms_role = Member().has_lms_role or user.is_system_manager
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
)


MAX_PERMISSION_BATCH = 200


@frappe.whitelist(methods=["GET", "POST"])
def get_doc_permissions_many(doctype: str, names: str | list[str]) -> dict[str, dict]:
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


@frappe.whitelist(methods=["GET"])
def get_payment_field_meta() -> dict:
	"""Labels and options of the LMS Payment fields the Transactions page shows, for Moderators."""
	frappe.only_for(MODERATOR_ROLES)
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


def get_file_info(file_url):
	"""Get file info for the given file URL."""
	file_info = frappe.db.get_value(
		"File", {"file_url": file_url}, ["file_name", "file_size", "file_url"], as_dict=1
	)
	return file_info


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - returns the site name and logos every public page already shows
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=1000, seconds=60 * 60)
def get_branding() -> dict:
	"""The site's name and logos from Website Settings."""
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


@frappe.whitelist(methods=["GET", "POST"])
def search_currencies(
	doctype: str,
	txt: str,
	searchfield: str | None = None,
	start: int = 0,
	page_len: int = 10,
	filters: dict | str | None = None,
) -> list:
	"""search_link `query` for the pricing pickers: LMS roles cannot read Currency."""
	frappe.only_for(STAFF_ROLES)
	if not isinstance(txt, str):
		frappe.throw(_("Search text must be text."))

	return frappe.get_all(
		"Currency",
		filters={"enabled": 1, "name": ["like", f"%{txt}%"]},
		fields=["name"],
		order_by="name",
		limit_start=cint(start),
		limit_page_length=min(cint(page_len) or 10, 50),
		as_list=True,
	)


def check_app_permission():
	"""Check if the user has permission to access the app."""
	if frappe.session.user == "Administrator":
		return True

	return Member().has_lms_role


@frappe.whitelist(methods=["POST"])
def remove_batch_assessments(batch: str, assessments: list):
	"""Drop assessment rows through the batch's own save, so its permissions and validate decide."""
	doc = frappe.get_doc("LMS Batch", batch)
	doc.set("assessment", [row for row in doc.assessment if row.name not in assessments])
	doc.save()


@frappe.whitelist(methods=["GET"])
def get_payment_gateway_details(payment_gateway: str) -> dict:
	"""A payment gateway's settings document and its fields, for Moderators."""
	frappe.only_for(MODERATOR_ROLES)
	gateway = frappe.get_doc("Payment Gateway", payment_gateway)

	if gateway.gateway_controller is None:
		try:
			data = frappe.get_doc(f"{payment_gateway} Settings").as_dict()
			meta = frappe.get_meta(f"{payment_gateway} Settings").fields
			doctype = f"{payment_gateway} Settings"
			docname = f"{payment_gateway} Settings"
		except Exception:
			frappe.throw(_("{0} Settings not found").format(payment_gateway))
	else:
		try:
			data = frappe.get_doc(gateway.gateway_settings, gateway.gateway_controller).as_dict()
			meta = frappe.get_meta(gateway.gateway_settings).fields
			doctype = gateway.gateway_settings
			docname = gateway.gateway_controller
		except Exception:
			frappe.throw(_("{0} Settings not found").format(payment_gateway))

	gateway_fields = get_transformed_fields(meta, data)

	return {
		"fields": gateway_fields,
		"data": data,
		"doctype": doctype,
		"docname": docname,
	}


def get_transformed_fields(meta: list, data: dict = None):
	transformed_fields = []
	for row in meta:
		if row.fieldtype not in ["Column Break", "Section Break"]:
			if row.fieldtype in ["Attach", "Attach Image"]:
				fieldtype = "Upload"
				if data and data.get(row.fieldname):
					data[row.fieldname] = get_file_info(data.get(row.fieldname))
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


@frappe.whitelist(methods=["GET"])
def get_new_gateway_fields(doctype: str) -> list[dict]:
	"""The fields of a `<Provider> Settings` doctype, for a Moderator adding that gateway."""
	frappe.only_for(MODERATOR_ROLES)
	if not doctype.endswith(" Settings"):
		frappe.throw(_("Only a payment provider's settings can be set up here."), frappe.PermissionError)
	try:
		meta = frappe.get_meta(doctype).fields
	except Exception:
		frappe.throw(_("{0} not found").format(doctype))

	transformed_fields = get_transformed_fields(meta)

	return transformed_fields


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_announcements(batch: str) -> list[dict]:
	"""A batch's announcements, newest first, for its learners and staff."""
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
def send_batch_announcement(batch: str, subject: str, content: str) -> None:
	"""Mail an announcement to a batch's learners. Batch staff only. The learners are
	BCC'd and looked up here, so the author never holds their addresses; the To: is the
	author's own address, so replies come back to them."""
	for value in (batch, subject, content):
		if not isinstance(value, str):
			frappe.throw(_("Batch, subject and content must be strings."))

	frappe.has_permission("LMS Batch", "write", doc=batch, throw=True)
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
		sender=frappe.session.user,
	)


def _send_batch_announcement(batch: str, subject: str, content: str, sender: str):
	from frappe.core.doctype.communication.email import _make

	communication = _make(
		doctype="LMS Batch",
		name=batch,
		recipients=frappe.utils.get_email_address(sender),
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
	fields = ("issue_date", "expiry_date", "template", "published", "course")
	values = {field: details.get(field) for field in fields}
	values["evaluator"] = get_evaluator_by_username(details.get("evaluator_username"))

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
def delete_course(course: str) -> None:
	"""Delete a course with its outline and learner records, for its authors."""
	if not can_author_course(course):
		frappe.throw(_("You do not have permission to delete this course."), frappe.PermissionError)
	require_existing("LMS Course", course)
	frappe.delete_doc("LMS Course", course)


@frappe.whitelist(methods=["POST"])
def delete_batch(batch: str) -> None:
	"""Delete a batch with its enrollments and classes, for its instructors."""
	if not can_instruct_batch(batch):
		frappe.throw(_("You do not have permission to delete this batch."), frappe.PermissionError)
	require_existing("LMS Batch", batch)
	# nosemgrep: lms-unjustified-ignore-permissions - can_instruct_batch is the gate; a tagged Course Creator holds no delete DocPerm
	frappe.delete_doc("LMS Batch", batch, ignore_permissions=True)


@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_notifications(filters: dict | None = None) -> list[dict]:
	"""The caller's latest 50 notifications, `filters` taking only `read`; senders by username."""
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


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_unread_notification_count() -> int:
	"""How many of the caller's notifications are unread."""
	return frappe.db.count("Notification Log", {"for_user": frappe.session.user, "read": 0})


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=60 * 60)
def send_contact_us_email(subject: str, content: str) -> str:
	"""Email the address configured in LMS Settings, images and all.

	The recipient is read here rather than taken from the request, which is what
	the browser's old call to frappe.core.doctype.communication.email.make did.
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
			"sender": get_email_address(),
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
		sender=get_formatted_email(frappe.session.user),
		subject=subject,
		content=body,
		inline_images=inline_images,
		communication=communication.name,
		message_id=message_id,
	)
	return communication.name


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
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
	# check_can_book_evaluation's rule: enrolled in a published, evaluated course, certificate bought if sold.
	can_book_evaluation = bool(
		membership
		and is_course_published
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


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_meta_info(type: str, route: str) -> list[dict]:
	"""The meta tags of a course or batch page, for those who may edit them."""
	if not isinstance(type, str) or not isinstance(route, str):
		frappe.throw(_("Meta type and route must be strings."))
	validate_meta_data_permissions(type, route)
	return frappe.get_all("Website Meta Tag", {"parent": f"{type}/{route}"}, ["name", "key", "value"])


@frappe.whitelist(methods=["POST"])
def update_meta_info(meta_type: str, route: str, meta_tags: list) -> None:
	"""Set a course or batch page's description and keywords, for its authors."""
	frappe.only_for(STAFF_ROLES)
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


def validate_meta_data_permissions(meta_type: str, route: str):
	if meta_type == "courses":
		allowed = can_author_course(route)
	elif meta_type == "batches":
		allowed = can_instruct_batch(route)
	else:
		allowed = False

	if not allowed:
		frappe.throw(_("You do not have permission to access these meta tags."), frappe.PermissionError)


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
@rate_limit(limit=1000, seconds=60 * 60)
def get_pwa_manifest() -> Response:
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


@frappe.whitelist(methods=["POST"])
def add_students_to_batch(
	batch: str,
	members: list | str,
	payment_details: dict | str | None = None,
	linked_payments: dict | str | None = None,
	member_payment_details: dict | str | None = None,
) -> dict:
	"""Enroll each member, a username or email, in the batch; one who cannot be added is reported
	in `errors`, except emails from a non-Moderator, which all go to `emails`. For a paid batch,
	`payment_details` records a received payment per member, `linked_payments` attaches existing
	ones and `member_payment_details` overrides payment values for named members."""
	if not isinstance(batch, str) or not frappe.db.exists("LMS Batch", batch):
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
		if not can_enroll_others("LMS Batch", batch):
			frappe.throw(_("You cannot record payments for this batch."), frappe.PermissionError)
		if get_paid_kind("LMS Batch", batch) != "batch":
			frappe.throw(_("Payments can only be recorded for a paid batch."))

	members = parse_members(members) if has_payments else parse_members(members, limit=None)
	details, linked, member_details = parse_payment_args(
		payment_details, linked_payments, member_payment_details, members
	)

	def enroll_one(member: str) -> str:
		user = require_user(member)
		payment = resolve_payment(user, member, "LMS Batch", batch, False, details, linked, member_details)
		if has_payments and not payment:
			frappe.throw(
				_("No payment was given for {0}. Add a payment for this student.").format(user.full_name)
			)
		frappe.get_doc(
			{"doctype": "LMS Batch Enrollment", "batch": batch, "member": user.name, "payment": payment}
		).insert()
		return "added"

	outcomes, errors = enroll_each(members, enroll_one)
	return {"added": outcomes.get("added", []), "emails": outcomes.get("emails", []), "errors": errors}


# Level-1 fields on LMS Enrollment that a course author sets here: can_enroll_others above authorised them for this course, which no DocPerm role can say.
ENROLLMENT_PURCHASE_FIELDS = ("purchased_certificate", "payment")


@frappe.whitelist(methods=["POST"])
def enroll_students_in_course(
	course: str,
	members: list | str,
	purchased_certificate: bool = False,
	payment_details: dict | str | None = None,
	linked_payments: dict | str | None = None,
	member_payment_details: dict | str | None = None,
) -> dict:
	"""Enroll each member, a username or email, in the course; one who cannot be enrolled is
	reported in `errors`, except emails from a non-Moderator, which all go to `emails`. With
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
		if kind is None:
			frappe.throw(_("Payments can only be recorded for a paid course or a purchased certificate."))

	members = parse_members(members)
	details, linked, member_details = parse_payment_args(
		payment_details, linked_payments, member_payment_details, members
	)
	for_certificate = kind == "certificate"

	def enroll_one(member: str) -> str:
		user = require_user(member)
		# Same lock order as LMSEnrollment.validate_duplicate_enrollment: course first.
		frappe.db.get_value("LMS Course", course, "name", for_update=True)
		existing = frappe.db.get_value(
			"LMS Enrollment",
			{"course": course, "member": user.name},
			["name", "purchased_certificate"],
			as_dict=True,
			for_update=purchased_certificate,
		)
		if existing and purchased_certificate and existing.purchased_certificate:
			frappe.throw(_("Certificate already purchased by {0}.").format(user.full_name))

		payment = resolve_payment(
			user, member, "LMS Course", course, for_certificate, details, linked, member_details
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
			enrollment.flags.ignore_permlevel_for_fields = ENROLLMENT_PURCHASE_FIELDS
			enrollment.save()
			return "upgraded"

		enrollment = frappe.get_doc(
			{
				"doctype": "LMS Enrollment",
				"course": course,
				"member": user.name,
				"purchased_certificate": int(purchased_certificate),
				"payment": payment,
			}
		)
		enrollment.flags.ignore_permlevel_for_fields = ENROLLMENT_PURCHASE_FIELDS
		enrollment.insert()
		return "added"

	outcomes, errors = enroll_each(members, enroll_one)
	return {
		"added": outcomes.get("added", []),
		"upgraded": outcomes.get("upgraded", []),
		"emails": outcomes.get("emails", []),
		"errors": errors,
	}


@frappe.whitelist(methods=["GET", "POST"])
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


@frappe.whitelist(methods=["GET", "POST"])
def search_users_to_enroll(
	enroll_doctype: str,
	enroll_docname: str,
	txt: str = "",
	include_enrolled: bool = False,
	page_length: int = 10,
	names: list | str | None = None,
) -> list[dict]:
	"""Enabled users matching `txt` who can be enrolled, or exactly the usernames in `names`
	to label chips, each named by username."""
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


LIVE_CLASS_LIST_FIELDS = (
	"name",
	"title",
	"description",
	"date",
	"time",
	"duration",
	"attendees",
	"join_url",
	"conferencing_provider",
	"batch_name",
	"invite_status",
)


@frappe.whitelist(methods=["GET", "POST"])
def get_batch_live_classes(filters: dict) -> list[dict]:
	"""The classes of `filters["batch_name"]` the caller may read, for the batch's Classes tab
	and schedule. Takes `filters` because the page lists them with createListResource."""
	batch = (filters or {}).get("batch_name")
	if not isinstance(batch, str):
		frappe.throw(_("Batch must be a string."))
	return get_readable_list(
		"LMS Live Class",
		filters={"batch_name": batch},
		fields=list(LIVE_CLASS_LIST_FIELDS),
		order_by="date asc, time asc",
	)


@frappe.whitelist(methods=["POST"])
def delete_programming_exercise(exercise: str) -> None:
	"""Delete an exercise and every submission to it, for those who may delete the exercise."""
	frappe.has_permission("LMS Programming Exercise", "delete", doc=exercise, throw=True)
	# The rows link to the exercise, so they go first. The exercise's authors may
	# clear every learner's row under it; the hook on each row agrees.
	submissions = frappe.get_all("LMS Programming Exercise Submission", {"exercise": exercise}, pluck="name")
	for submission in submissions:
		frappe.delete_doc("LMS Programming Exercise Submission", submission)
	frappe.delete_doc("LMS Programming Exercise", exercise)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_lesson_completion_stats(course: str) -> list[dict]:
	"""Per lesson, how many learners completed it and their average watch time, for the course's authors."""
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


@frappe.whitelist(methods=["POST"])
def clear_demo_data() -> None:
	"""Remove the example course, batch and sample learners setup created. Moderators only."""
	frappe.only_for(MODERATOR_ROLES)
	if not frappe.db.get_single_value("LMS Settings", "demo_data_present"):
		frappe.throw(_("This site has no demo data to clear."))
	from lms.demo.demo_data import clear_demo_data as clear

	clear()


@frappe.whitelist(methods=["GET", "POST"])
def search_users_by_role(
	txt: str = "",
	roles: str | list | None = None,
	page_length: int = 10,
	names: str | list | None = None,
) -> list[dict]:
	"""Users with `roles` in search_link format, each named by username, never by user ID
	or email: for users created before Frappe v17 the ID is the email. `txt` matches the full
	name or username; `names`, a list of usernames, skips the match and returns those users."""
	frappe.only_for(STAFF_ROLES)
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
		["username", "is", "set"],
	]
	or_filters = None
	limit = min(cint(page_length) or 10, 50)
	if names:
		filters.append(["username", "in", names[:50]])
	else:
		or_filters = [
			["full_name", "like", f"%{txt}%"],
			["username", "like", f"%{txt}%"],
		]

	results = frappe.get_all(
		"User",
		filters=filters,
		or_filters=or_filters,
		fields=["username", "full_name", "user_image"],
		limit_page_length=limit,
		order_by="full_name asc",
	)

	return [
		{
			"value": r.username,
			"description": r.full_name or r.username,
			"label": r.full_name or r.username,
			"user_image": r.user_image,
		}
		for r in results
	]


@frappe.whitelist(methods=["GET"])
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


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_assessment_access(doctype: str, name: str) -> AssessmentAccess:
	"""Who an assessment is shared with, by username, for anyone who may read it."""
	_check_assessment_doctype(doctype)
	frappe.has_permission(doctype, "read", doc=name, throw=True)
	return get_access(doctype, name)


@frappe.whitelist(methods=["POST"])
def set_assessment_access(doctype: str, name: str, general_access: str, people: list) -> AssessmentAccess:
	"""Set an assessment's general access and replace its shares; for its authors,
	editors and Moderators. `people` holds `{username, access: "read" | "write"}`."""
	_check_assessment_doctype(doctype)
	return set_access(doctype, name, general_access, people)


def _check_assessment_doctype(doctype: str) -> None:
	if doctype not in ASSESSMENT_DOCTYPES:
		frappe.throw(_("Invalid assessment type"))


def _author_rows(authors: list[str]) -> list[dict]:
	"""Read through get_all so a reviewer needs no User read."""
	fields = ["name", "full_name", "user_image"]
	users = {user.name: user for user in frappe.get_all("User", {"name": ("in", authors)}, fields)}
	return [
		users.get(author) or {"name": author, "full_name": author, "user_image": None} for author in authors
	]


@frappe.whitelist(methods=["POST"])
def export_course_as_zip(course_name: str) -> None:
	"""Download the course as a ZIP, for System Managers."""
	frappe.only_for(Role.SYSTEM_MANAGER)
	export_course_zip(course_name)


# POST only: frappe rolls back a GET request, and the rollback deletes the new File and its ZIP.
@frappe.whitelist(methods=["POST"])
def export_course_as_file(course_name: str) -> str:
	"""Export the course as a ZIP kept as a private File, and return its file_url, for a caller that
	cannot take a download. The File is attached to nothing, so only the exporter can open it."""
	frappe.only_for(Role.SYSTEM_MANAGER)
	return export_course_zip(course_name, as_file=True)


@frappe.whitelist(methods=["POST"])
def upload_zip():
	"""Save a course archive (System Manager) or a SCORM package (course builders) as a private File.

	upload_file refuses a ZIP from anyone without desk access, which is every LMS
	role, so the people who build courses could not upload either."""
	frappe.only_for([*MODERATOR_ROLES, "Course Creator"])
	upload = frappe.request.files.get("file")
	if not upload or not (upload.filename or "").lower().endswith(".zip"):
		frappe.throw(_("Please upload a ZIP file."))

	content = read_upload_chunk(upload)
	if content is None:
		return None
	if not zipfile.is_zipfile(io.BytesIO(content)):
		frappe.throw(_("This file is not a valid ZIP archive."))

	# Inserted under the caller's own File permissions; File applies the size limit.
	file = frappe.get_doc(
		{"doctype": "File", "file_name": upload.filename, "is_private": 1, "content": content}
	).insert()
	return file.as_dict()


def read_upload_chunk(upload) -> bytes | None:
	"""Buffer one chunk as frappe.handler.upload_file does. Returns the whole file after the last chunk."""
	current_chunk = cint(frappe.form_dict.chunk_index)
	total_chunks = cint(frappe.form_dict.total_chunk_count) or 1
	total_file_size = cint(frappe.form_dict.total_file_size)
	check_upload_size(total_file_size)

	temp_path = get_chunk_temp_path(upload.filename)
	with temp_path.open("ab" if current_chunk > 0 else "wb") as f:
		f.seek(cint(frappe.form_dict.chunk_byte_offset))
		f.write(upload.stream.read())

	uploaded_size = temp_path.stat().st_size
	try:
		check_upload_size(uploaded_size)
	except MaxFileSizeReachedError:
		temp_path.unlink()
		raise

	if uploaded_size < total_file_size or current_chunk != total_chunks - 1:
		return None
	content = temp_path.read_bytes()
	temp_path.unlink()
	return content


# shortcut: copies frappe.handler.get_chunk_temp_path and frappe.storage.upload.check_declared_size,
# which Frappe before November 2026 lacks; call those once LMS requires a Frappe that has them.
def get_chunk_temp_path(filename: str) -> Path:
	"""Private buffer for an unfinished chunked upload, not shared across users."""
	key = hashlib.sha256(f"{frappe.session.user}:1:{filename}".encode()).hexdigest()[:32]
	return Path(get_files_path(f".temp-{key}", is_private=1))


def check_upload_size(size: int):
	max_file_size = get_max_file_size()
	if size > max_file_size:
		frappe.throw(
			_("File size exceeded the maximum allowed size of {0} MB").format(max_file_size / 1048576),
			exc=MaxFileSizeReachedError,
		)


@frappe.whitelist(methods=["POST"])
def import_course_from_zip(zip_file_path: str):
	"""`zip_file_path` is the file_url of a ZIP the caller uploaded, or may otherwise read.

	Returns the new course and the people it could not map to a user here."""
	frappe.only_for(Role.SYSTEM_MANAGER)
	zip_path = get_uploaded_zip_path(zip_file_path)
	return import_course_zip(os.path.relpath(zip_path, frappe.get_site_path()))


@frappe.whitelist(methods=["POST"])
def delete_category(category: str):
	"""Unlink a category from every course and batch, then delete it.

	LMS Course.category and LMS Batch.category are Link fields, so Frappe
	refuses to delete a category that is still in use. Clearing the references
	first keeps the two steps in one transaction.
	"""
	frappe.only_for(MODERATOR_ROLES)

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


@frappe.whitelist(methods=["GET"])
def get_system_preferences() -> dict:
	"""The site language, time zone and the time zones to choose from."""
	from frappe.core.doctype.user.user import get_timezones

	return {
		"language": frappe.db.get_single_value("System Settings", "language"),
		"time_zone": frappe.db.get_single_value("System Settings", "time_zone"),
		"timezones": get_timezones().get("timezones", []),
	}


@frappe.whitelist(methods=["POST"])
def set_system_preferences(language: str | None = None, time_zone: str | None = None) -> None:
	"""Set the site language and time zone, for System Managers."""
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
