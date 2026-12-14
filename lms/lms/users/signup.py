import time

import frappe
from frappe import _
from frappe.core.doctype.user.user import User
from frappe.model.document import Document
from frappe.model.naming import append_number_if_name_exists
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, escape_html, random_string, validate_email_address
from frappe.website.doctype.website_settings.website_settings import get_signup_roles
from frappe.website.utils import cleanup_page_name, is_signup_disabled

from lms.lms.roles import Role, get_user_by_email
from lms.lms.utils import get_country_code, get_lms_route

try:
	from frappe.core.doctype.user.user import get_signup_limit
except ImportError:
	# Frappe v16 has no per-minute sign-up setting; 500 is its default on develop.
	def get_signup_limit() -> int:
		return 500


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


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=get_signup_limit, seconds=60)
def sign_up(email: str, full_name: str, verify_terms: bool, user_category: str) -> tuple[int, str]:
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

	signup_roles = get_signup_roles()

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
				}
			)
			# nosemgrep: lms-unjustified-ignore-permissions - a guest signing up holds no right to make a User
			user.flags.ignore_permissions = True
			user.flags.ignore_password_policy = True
			user.append_roles(*signup_roles)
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


def set_country_from_ip(login_manager: object = None, user: str | None = None) -> None:
	if not user and login_manager:
		user = login_manager.user
	if frappe.db.get_value("User", user, "country"):
		return
	frappe.db.set_value("User", user, "country", get_country_code())


def on_login(login_manager: frappe._dict) -> None:
	# Frappe v15/v16's email-link login keeps the email as typed (frappe/frappe#46538).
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
