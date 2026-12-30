import time

import frappe
from frappe import _
from frappe.model.naming import append_number_if_name_exists
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, escape_html, random_string
from frappe.website.utils import cleanup_page_name, is_signup_disabled

from lms.lms.uploads import is_learner_only
from lms.lms.utils import get_country_code, get_lms_route, validate_image


def validate_username_duplicates(doc, method):
	while not doc.username or doc.username_exists():
		doc.username = append_number_if_name_exists(
			doc.doctype, cleanup_page_name(doc.full_name), fieldname="username"
		)
	if " " in doc.username:
		doc.username = doc.username.replace(" ", "")

	if len(doc.username) < 4:
		doc.username = doc.email.replace("@", "").replace(".", "")


def publish_profile_images(doc, method=None):
	"""User validate: everyone sees the profile and cover image, so the user's own upload is made public."""
	for fieldname in ("user_image", "cover_image"):
		if not doc.get(fieldname) or not doc.has_value_changed(fieldname):
			continue
		doc.set(fieldname, validate_image(doc.get(fieldname)))
		if doc.get(fieldname).startswith("/private/") and is_learner_only():
			# Saved as it is, only the learner would see it.
			frappe.throw(_("Please use a PNG, JPEG, GIF or WebP image."))


def add_lms_student_role(doc, method):
	doc.append_roles("LMS Student")


def get_signup_limit() -> int:
	"""Website Settings' sign-ups per minute, the field frappe develop limits its
	own sign-up by; version-16 has no such field, so its sites get develop's default."""
	return cint(frappe.db.get_single_value("Website Settings", "max_signups_per_minute")) or 500


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=lambda: get_signup_limit(), seconds=60)
def sign_up(email: str, full_name: str, verify_terms: bool, user_category: str):
	"""Answers the same for every address: an account's existence, and whether it
	is disabled, are not for a guest to learn. No mail goes to an existing
	address either: the sign-up limit is far looser than the reset limit."""
	if is_signup_disabled():
		frappe.throw(_("Sign Up is disabled"), title=_("Not Allowed"))

	# Before the lookup, so the cap reads the same whatever the address. A 429
	# with a JSON body is what the sign-up page knows how to show.
	max_signups_allowed_per_hour = cint(frappe.get_system_settings("max_signups_allowed_per_hour") or 300)
	users_created_past_hour = frappe.db.get_creation_count("User", 60)
	if users_created_past_hour >= max_signups_allowed_per_hour:
		frappe.throw(
			_(
				"Too many users signed up recently, so the registration is disabled. Please try back in an hour"
			),
			frappe.RateLimitExceededError,
			title=_("Temporarily Disabled"),
		)

	reply = signed_up_reply()
	if frappe.db.get("User", {"email": email}):
		return reply

	default_role = frappe.db.get_single_value("Portal Settings", "default_role")

	# Concurrent signups deadlock on User insert (Frappe doesn't retry 1213); retry, and append roles pre-insert to keep it to one transaction.
	for attempt in range(3):
		try:
			user = frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": escape_html(full_name),
					"verify_terms": verify_terms,
					"user_category": user_category,
					"country": "",
					"enabled": 1,
					"new_password": random_string(10),
					"user_type": "Website User",
				}
			)
			user.flags.ignore_permissions = True
			user.flags.ignore_password_policy = True
			if default_role:
				user.append_roles(default_role)
			user.insert()
			break
		except frappe.DuplicateEntryError:
			# A concurrent signup for the same email won the race.
			frappe.db.rollback()
			return reply
		except frappe.QueryDeadlockError:
			frappe.db.rollback()
			if attempt == 2:
				raise
			time.sleep(0.1 * (attempt + 1))

	set_country_from_ip(None, user.name)
	return reply


def signed_up_reply() -> tuple[int, str]:
	"""One reply for every address, from one question: can the site send mail.
	The welcome mail asks the same, so a new user's inbox matches the answer.
	The page shows code 1 as success and code 2 as "ask your administrator"."""
	from frappe.email.doctype.email_account.email_account import EmailAccount

	if EmailAccount.find_default_outgoing():
		return 1, _("If this email can be used, you will get an email with the next step.")
	return 2, _("Signup successful. Please ask your administrator to verify your sign-up.")


def set_country_from_ip(login_manager: object = None, user: str = None):
	if not user and login_manager:
		user = login_manager.user
	user_country = frappe.db.get_value("User", user, "country")
	if user_country:
		return
	frappe.db.set_value("User", user, "country", get_country_code())
	return


def on_login(login_manager):
	# Frappe v15/v16's email-link login keeps the email as typed (frappe/frappe#46538).
	login_manager.user = frappe.db.get_value("User", login_manager.user, "name") or login_manager.user
	default_app = frappe.db.get_single_value("System Settings", "default_app")
	if default_app == "lms":
		frappe.local.response["home_page"] = get_lms_route()


def update_copied_names(user, method=None):
	"""LMS records keep a copy of a person's name (learner, evaluator, mentor) for
	certificates, lists and reports, so a name changed on the profile must reach
	the records already made."""
	if not user.has_value_changed("full_name"):
		return
	for doctype, fieldname, link_field in _fields_copying_full_name():
		table = frappe.qb.DocType(doctype)
		(
			frappe.qb.update(table)
			.set(table[fieldname], user.full_name)
			.where(table[link_field] == user.name)
		).run()
		# A later save fetches the name again from cached copies of these records.
		frappe.clear_document_cache(doctype)


# A Course Evaluator is named after its user, so a link to one holds the user's name too.
PERSON_DOCTYPES = ("User", "Course Evaluator")


def _fields_copying_full_name() -> list[tuple[str, str, str]]:
	"""(doctype, field, link field) for every LMS field that fetches a person's full name."""
	DocField = frappe.qb.DocType("DocField")
	DocType = frappe.qb.DocType("DocType")
	rows = (
		frappe.qb.from_(DocField)
		.join(DocType)
		.on(DocType.name == DocField.parent)
		.select(DocField.parent, DocField.fieldname, DocField.fetch_from)
		.where(DocField.fetch_from.like("%.full_name"))
		.where(DocType.module == "LMS")
		.where(DocType.issingle == 0)
		.where(DocType.is_virtual == 0)
	).run()
	fields = []
	for doctype, fieldname, fetch_from in rows:
		link_field = fetch_from.split(".")[0]
		link = frappe.get_meta(doctype).get_field(link_field)
		if link and link.fieldtype == "Link" and link.options in PERSON_DOCTYPES:
			fields.append((doctype, fieldname, link_field))
	return fields
