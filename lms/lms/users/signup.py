import re
import time
from collections.abc import Callable
from functools import wraps

import frappe
from frappe import _
from frappe.core.doctype.user.user import User
from frappe.model.document import Document
from frappe.model.naming import append_number_if_name_exists
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, escape_html, get_user_by_email, random_string, validate_email_address
from frappe.website.utils import cleanup_page_name, is_signup_disabled
from frappe.www.login import sanitize_redirect

from lms.lms.compat import get_signup_limit, get_signup_roles
from lms.lms.pricing import get_country_code
from lms.lms.roles import Role
from lms.lms.utils import get_lms_route

MIN_USERNAME_LENGTH = 4


def set_username(doc: User, method: str | None = None) -> None:
	"""Give every user a unique username of at least MIN_USERNAME_LENGTH characters.

	Usernames are public (profile URLs, mentions), so they come from the user's
	name and never from their email."""
	username = (doc.username or "").replace(" ", "")
	if len(username) >= MIN_USERNAME_LENGTH and not doc.username_exists(username):
		doc.username = username
		return

	base = cleanup_page_name(doc.full_name or "") or "user"
	if len(base) < MIN_USERNAME_LENGTH:
		base = f"{base}-{frappe.generate_hash(length=MIN_USERNAME_LENGTH)}"
	doc.username = append_number_if_name_exists("User", base, fieldname="username")


def add_lms_student_role(doc: User, method: str | None = None) -> None:
	doc.append_roles(Role.STUDENT)


def get_hourly_signups() -> int:
	"""Sign-ups accepted from one address in an hour. A school behind one address can
	raise it with `lms_signups_per_hour` in its site config."""
	return cint(frappe.conf.get("lms_signups_per_hour")) or 10


def get_hourly_signup_attempts() -> int:
	return 3 * get_hourly_signups()


@rate_limit(limit=get_hourly_signups, seconds=60 * 60)
def count_accepted_signup() -> None:
	"""Refuse an address's 11th accepted sign-up in an hour, whether or not the account exists:
	counting new accounts only would tell a guest which addresses have one."""


def log_signup(subject: str, status: str, user: str = "Guest") -> None:
	"""Deferred, so that the entry outlives the rollback of a refused request."""
	frappe.get_doc(
		{
			"doctype": "Activity Log",
			"subject": subject,
			"status": status,
			"user": user,
			"ip_address": frappe.local.request_ip,
		}
	).deferred_insert()


def log_refused_signup(email: str, error: Exception) -> None:
	ip = frappe.local.request_ip
	if isinstance(error, frappe.RateLimitExceededError):
		# One entry an hour for each address, or a flood of sign-ups would flood the log.
		key = frappe.cache.make_key(f"lms_signup_limit_logged:{ip}")
		if not frappe.cache.set(key, 1, ex=60 * 60, nx=True):  # nosemgrep: frappe-cache-breaks-multitenancy
			return
	email = email.strip()
	name, _at, domain = email.rpartition("@")
	masked = f"{name[:1]}***@{domain}"[:140]
	# Frappe's message for a malformed email quotes a part of it, escaped, which the mask would miss.
	# Any other error, a database one say, can hold the form's values.
	is_readable = isinstance(error, frappe.ValidationError) and not isinstance(
		error, frappe.InvalidEmailAddressError
	)
	reason = str(error) if is_readable else type(error).__name__
	if email:
		reason = re.sub(re.escape(email), lambda _match: masked, reason, flags=re.IGNORECASE)
	log_signup(escape_html(f"Sign-up refused for {masked}: {reason}"[:500]), "Failed")


def logs_refusals(sign_up: Callable) -> Callable:
	@wraps(sign_up)
	def wrapper(email: str, *args: object, **kwargs: object) -> tuple[int, str]:
		try:
			return sign_up(email, *args, **kwargs)
		except Exception as error:
			log_refused_signup(email, error)
			raise

	return wrapper


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["POST"])
@logs_refusals
@rate_limit(limit=get_signup_limit, seconds=60)
@rate_limit(limit=get_hourly_signup_attempts, seconds=60 * 60)
def sign_up(
	email: str,
	full_name: str,
	verify_terms: bool = False,
	user_category: str = "",
	redirect_to: str | None = None,
) -> tuple[int, str]:
	"""Answers the same for every address: an account's existence, and whether it
	is disabled, are not for a guest to learn. No mail goes to an existing
	address either: the sign-up limit is far looser than the reset limit.

	Also answers Frappe's own sign-up, whose form sends `redirect_to` and no terms or category."""
	check_signup_is_open()
	# Before the lookup too: only a new account would be refused for them.
	first_name = validate_signup_form(full_name, user_category)
	# A malformed email signs nobody up, so it must not use up an accepted sign-up.
	validate_email_address(email, throw=True)
	redirect_to = sanitize_redirect(redirect_to)
	count_accepted_signup()

	reply = signed_up_reply()
	# As Frappe stores it, or an address typed with a space would miss its account here.
	email = email.strip().lower()
	if existing := frappe.db.get("User", {"email": email}):
		log_signup("Sign-up refused: the address has an account", "Failed", existing.name)
		return reply

	user = insert_signup(
		{
			"email": email,
			"first_name": first_name,
			"verify_terms": verify_terms,
			"user_category": user_category,
			"country": "",
		}
	)
	if not user:
		log_signup("Sign-up refused: the address has an account", "Failed")
		return reply

	set_country_from_ip(None, user.name)
	if redirect_to:
		frappe.cache.hset("redirect_after_login", user.name, redirect_to)
	log_signup("Signed up", "Success", user.name)
	return reply


def insert_signup(values: dict) -> User | None:
	"""The new user, or None when a concurrent sign-up for the same email won the race."""
	signup_roles = get_signup_roles()
	# Concurrent signups deadlock on User insert (Frappe doesn't retry 1213); retry, and append roles pre-insert to keep it to one transaction.
	for attempt in range(3):
		user = frappe.get_doc({"doctype": "User", "enabled": 1, "new_password": random_string(10), **values})
		# nosemgrep: lms-unjustified-ignore-permissions - a guest signing up holds no right to make a User
		user.flags.ignore_permissions = True
		user.flags.ignore_password_policy = True
		user.append_roles(*signup_roles)
		try:
			return user.insert()
		except (frappe.DuplicateEntryError, frappe.UniqueValidationError, frappe.QueryDeadlockError) as error:
			frappe.db.rollback()
			# Frappe queues "already exists" for the page, which tells a guest of the account.
			frappe.clear_messages()
			# v17's user IDs are not emails, so there the email's unique index refuses the loser.
			if isinstance(error, frappe.DuplicateEntryError) or frappe.db.exists(
				"User", {"email": values["email"]}
			):
				return None
			if attempt == 2:
				raise
			time.sleep(0.1 * (attempt + 1))


def check_signup_is_open() -> None:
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


# The username is made from the name, and may get a number behind it in its 140 characters.
MAX_NAME_LENGTH = 130


def validate_signup_form(full_name: str, user_category: str) -> str:
	"""Returns the name to store."""
	first_name = escape_html(full_name.strip())
	if not first_name or len(first_name) > MAX_NAME_LENGTH:
		frappe.throw(_("Enter your name, in up to {0} characters.").format(MAX_NAME_LENGTH))
	categories = (frappe.get_meta("User").get_options("user_category") or "").split("\n")
	if user_category and user_category not in categories:
		frappe.throw(_("Choose one of the listed categories."))
	return first_name


def signed_up_reply() -> tuple[int, str]:
	"""One reply for every address, from one question: can the site send mail.
	The welcome mail asks the same, so a new user's inbox matches the answer.
	The page shows code 1 as success and code 2 as "ask your administrator"."""
	from frappe.email.doctype.email_account.email_account import EmailAccount

	if EmailAccount.find_default_outgoing():
		return 1, _("If this email can be used, you will get an email with the next step.")
	return 2, _("Signup successful. Please ask your administrator to verify your sign-up.")


def set_country_from_ip(login_manager: object = None, user: str | None = None) -> None:
	if not user and login_manager:
		user = login_manager.user
	if frappe.db.get_value("User", user, "country"):
		return
	frappe.db.set_value("User", user, "country", get_country_code())


def on_login(login_manager: frappe._dict) -> None:
	# Before v16.68, Frappe's email-link login keeps the email as typed (frappe/frappe#46538).
	login_manager.user = (
		frappe.db.get_value("User", login_manager.user, "name")
		or get_user_by_email(login_manager.user)
		or login_manager.user
	)
	default_app = frappe.db.get_single_value("System Settings", "default_app")
	if default_app == "lms":
		frappe.local.response["home_page"] = get_lms_route()


def process_user_names(
	first_name: str | None, last_name: str | None, full_name: str | None
) -> tuple[str | None, str | None, str]:
	if not first_name and full_name:
		name_parts = full_name.split()
		first_name = name_parts[0] if name_parts else "User"
		last_name = " ".join(name_parts[1:]) if len(name_parts) > 1 else ""

	if not full_name:
		full_name = f"{first_name} {last_name or ''}".strip()

	return first_name, last_name or "", full_name


def create_user_document(
	email: str,
	first_name: str,
	last_name: str,
	full_name: str,
	user_image: str | None = None,
	roles: list[str] | None = None,
	ignore_permissions: bool = False,
) -> Document:
	user_doc = frappe.new_doc("User")
	user_doc.email = email
	user_doc.first_name = first_name
	user_doc.last_name = last_name
	user_doc.full_name = full_name
	user_doc.user_image = user_image
	user_doc.send_welcome_email = False
	if not roles:
		roles = ["LMS Student"]
	for role in roles:
		user_doc.append("roles", {"role": role})
	user_doc.insert(ignore_permissions=ignore_permissions)
	return user_doc


def create_user(
	email: str,
	first_name: str | None = None,
	last_name: str | None = None,
	full_name: str | None = None,
	user_image: str | None = None,
	roles: list[str] | None = None,
	ignore_permissions: bool = False,
) -> Document:
	validate_email_address(email, True)
	existing_user = get_user_by_email(email)
	if existing_user:
		return frappe.get_doc("User", existing_user)

	first_name, last_name, full_name = process_user_names(first_name, last_name, full_name)
	user_doc = create_user_document(
		email, first_name, last_name, full_name, user_image, roles, ignore_permissions=ignore_permissions
	)
	return user_doc


# They copy their member's username, which the app links profiles with.
USERNAME_COPIES = (
	"LMS Badge Assignment",
	"LMS Batch Enrollment",
	"LMS Enrollment",
	"LMS Live Class Participant",
	"LMS Video Watch Duration",
)


def update_username_copies(doc: User, method: str | None = None) -> None:
	"""User on_update."""
	if doc.has_value_changed("username"):
		for doctype in USERNAME_COPIES:
			frappe.db.set_value(
				doctype, {"member": doc.name}, "member_username", doc.username, update_modified=False
			)


# A Course Evaluator is named after its user, so a link to one holds the user's name too.
PERSON_DOCTYPES = ("User", "Course Evaluator")


def update_copied_names(doc: User, method: str | None = None) -> None:
	"""User on_update. LMS records copy a person's name (learner, evaluator, mentor) for
	certificates, lists and reports, so a profile name change must reach existing ones."""
	if not doc.has_value_changed("full_name"):
		return
	for doctype, fieldname, link_field in get_fields_copying_full_name():
		table = frappe.qb.DocType(doctype)
		(
			frappe.qb.update(table).set(table[fieldname], doc.full_name).where(table[link_field] == doc.name)
		).run()
		# A later save fetches the name again from cached copies of these records.
		frappe.clear_document_cache(doctype)


def get_fields_copying_full_name() -> list[tuple[str, str, str]]:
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
