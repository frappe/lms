import time

import frappe
from frappe import _
from frappe.core.doctype.user.user import User
from frappe.core.doctype.user.user import user_query as frappe_user_query
from frappe.integrations.frappe_providers.frappecloud_billing import current_site_info, is_fc_site
from frappe.model.naming import append_number_if_name_exists
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, escape_html, random_string
from frappe.website.doctype.website_settings.website_settings import get_signup_roles
from frappe.website.utils import cleanup_page_name, is_signup_disabled

from lms.lms.access.authored import is_site_administrator
from lms.lms.html_sanitizer import sanitize_rich_text
from lms.lms.people import forget_evaluator
from lms.lms.roles import LMS_ROLES, MODERATOR_ROLES, Member, Role, get_user_by_email
from lms.lms.utils import get_country_code, get_lms_route, resolve_page_length

try:
	from frappe.core.doctype.user.user import get_signup_limit
except ImportError:
	# Frappe v16 has no per-minute sign-up setting; 500 is its default on develop.
	def get_signup_limit() -> int:
		return 500


MIN_USERNAME_LENGTH = 4
# Matches SETTINGS_PAGE_LENGTH in the frontend, which pages `start` by this.
MEMBERS_PAGE_LENGTH = 13
MEMBER_FIELDS = ["name", "email", "full_name", "user_image", "username", "last_active"]
MEMBER_PROFILE_FIELDS = ("first_name", "last_name", "username", "phone", "mobile_no", "location", "bio")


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


@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def user_query(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | None = None
) -> list:
	"""The User Link search (standard_queries). Frappe's, which matches and returns emails, only
	for those who may read User anyway; everyone else gets search_user_ids."""
	if not frappe.only_has_select_perm("User"):
		return frappe_user_query(doctype, txt, searchfield, start, page_len, filters)
	return search_user_ids(doctype, txt, searchfield, start, page_len, filters)


@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def search_user_ids(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | None = None
) -> list[tuple[str, str, str]]:
	"""Users as (user ID, full name, username), for Link fields that store user IDs: Desk's,
	and the Moderator settings pickers. A Course Evaluator search lists evaluators only.
	Matched as in get_users; those who may read User also find a user by exact ID, which is
	how a picker shows the name of the user it holds."""
	conditions = []
	if doctype == "Course Evaluator":
		conditions.append(["name", "in", frappe.get_all("Course Evaluator", pluck="name")])
	exact_id = None if frappe.only_has_select_perm("User") else txt
	return get_users(txt, start, page_len, ["name", "full_name", "username"], conditions, exact_id)


@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def search_users(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | None = None
) -> list[tuple[str, str]]:
	"""Users as (username, full name), for the LMS pickers, which hold usernames."""
	return get_users(txt, start, page_len, ["username", "full_name"])


def get_users(
	txt: str,
	start: int,
	page_len: int,
	fields: list[str],
	conditions: list | None = None,
	exact_id: str | None = None,
) -> list[tuple]:
	"""Enabled users matched on the full name or username, never on the user ID or email,
	which are the same for users created before Frappe v17. Link `filters` are ignored, as a
	filter on email would test an address. Learners find only themselves."""
	conditions = [
		*(conditions or []),
		["enabled", "=", 1],
		["username", "is", "set"],
		["name", "not in", frappe.STANDARD_USERS],
	]
	if Member().is_learner_only:
		conditions.append(["name", "=", frappe.session.user])
	or_filters = [["full_name", "like", f"%{txt}%"], ["username", "like", f"%{txt}%"]]
	if exact_id:
		or_filters.append(["name", "=", exact_id])
	return frappe.get_all(
		"User",
		filters=conditions,
		or_filters=or_filters,
		fields=fields,
		order_by="full_name asc",
		limit_start=start,
		limit_page_length=page_len,
		as_list=True,
	)


def search_mentions(search_term: str, page_length: int) -> list[dict]:
	"""Frappe's @mention list, matched on the full name or username, without emails. The id is
	the user ID, which Frappe's mention notifications need."""
	users = frappe.get_all(
		"User",
		filters={
			"enabled": 1,
			"allowed_in_mentions": 1,
			"user_type": "System User",
			"username": ["is", "set"],
			"name": ["not in", frappe.STANDARD_USERS],
		},
		or_filters=[["full_name", "like", f"%{search_term}%"], ["username", "like", f"%{search_term}%"]],
		fields=["name", "username", "full_name"],
		order_by="full_name asc",
		limit_page_length=page_length,
	)
	return [
		{
			"id": user.name,
			"value": user.full_name or user.username,
			"link": get_lms_route(f"user/{user.username}"),
		}
		for user in users
	]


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


def on_login(login_manager) -> None:
	# Frappe v15/v16's email-link login keeps the email as typed (frappe/frappe#46538).
	login_manager.user = (
		frappe.db.get_value("User", login_manager.user, "name")
		or get_user_by_email(login_manager.user)
		or login_manager.user
	)
	default_app = frappe.db.get_single_value("System Settings", "default_app")
	if default_app == "lms":
		frappe.local.response["home_page"] = get_lms_route()


@frappe.whitelist(methods=["GET"])
def get_member(member: str) -> dict:
	"""One member (enabled or not) with their LMS roles, for the member edit form. Moderators only."""
	frappe.only_for(MODERATOR_ROLES)
	member = member.strip()
	if not member or member in ("Administrator", "Guest"):
		frappe.throw(_("Invalid member."), frappe.ValidationError)

	row = frappe.db.get_value("User", member, MEMBER_FIELDS, as_dict=True)
	if not row:
		frappe.throw(_("Member {0} does not exist.").format(member), frappe.DoesNotExistError)
	row.roles = Member(row.name).lms_roles
	return row


@frappe.whitelist(methods=["GET"])
def get_members(
	start: int = 0,
	search: str | None = None,
	role: str = "All",
	limit_page_length: int | str | None = None,
) -> list[dict]:
	"""Enabled members with their LMS roles, filtered by `role` and a name/email `search`. Moderators only."""
	frappe.only_for(MODERATOR_ROLES)
	if role not in ("All", *LMS_ROLES):
		frappe.throw(_("Invalid role filter."), frappe.ValidationError)

	filters = [["enabled", "=", 1], ["name", "not in", ["Administrator", "Guest"]]]
	if role != "All":
		filters.append(["Has Role", "role", "=", role])
	or_filters = {"full_name": ["like", f"%{search}%"], "email": ["like", f"%{search}%"]} if search else {}

	members = frappe.get_all(
		"User",
		filters=filters,
		or_filters=or_filters,
		fields=MEMBER_FIELDS,
		page_length=resolve_page_length(limit_page_length, default=MEMBERS_PAGE_LENGTH),
		start=start,
	)
	for member in members:
		member.roles = Member(member.name).lms_roles
	return members


@frappe.whitelist(methods=["POST"])
def add_member(
	email: str,
	first_name: str | None = None,
	last_name: str | None = None,
	profile: dict | str | None = None,
) -> dict:
	"""Add a learner from the members screens. Moderators have no create on User,
	so this is the one way in, and it gives no role but LMS Student. The profile is
	saved in the same request, so a failed save adds nobody."""
	frappe.only_for(MODERATOR_ROLES)
	# Lowercased as User names are, so the duplicate check below matches them.
	email = (email or "").strip().lower()
	# validate_email_address returns every valid address it finds, joined by
	# commas, so a list of addresses would pass a plain truth check.
	if "," in email or frappe.utils.validate_email_address(email) != email:
		frappe.throw(_("Enter a valid email address."))
	if frappe.db.exists("User", {"email": email}):
		frappe.throw(_("{0} is already a member.").format(frappe.bold(email)), frappe.DuplicateEntryError)

	user = frappe.get_doc(
		{
			"doctype": "User",
			"email": email,
			"first_name": (first_name or "").strip() or None,
			"last_name": (last_name or "").strip() or None,
		}
	)
	set_member_profile(user, profile)
	# nosemgrep: lms-unjustified-ignore-permissions - Moderators add members here only; the user gets only LMS Student
	user.insert(ignore_permissions=True)
	return {"name": user.name, "email": user.email, "full_name": user.full_name, "username": user.username}


@frappe.whitelist(methods=["POST"])
def update_member(member: str, profile: dict | str) -> dict:
	"""Save the profile fields the members screen edits. Email, password and the
	rest of the account stay out of reach; roles go through set_member_roles."""
	frappe.only_for(MODERATOR_ROLES)
	if member in ("Administrator", "Guest") or not frappe.db.exists("User", member):
		frappe.throw(_("Member {0} does not exist.").format(member), frappe.DoesNotExistError)
	check_can_manage_member(member)

	user = frappe.get_doc("User", member)
	set_member_profile(user, profile)
	# nosemgrep: lms-unjustified-ignore-permissions - Moderators edit only the profile fields above, never a System Manager's
	user.save(ignore_permissions=True)
	return {"name": user.name, "full_name": user.full_name}


def set_member_profile(user: User, profile: dict | str | None) -> None:
	"""Copy only the profile fields onto the user; the rest of the account stays as it is."""
	profile = frappe.parse_json(profile) or {}
	user.update({field: profile[field] for field in MEMBER_PROFILE_FIELDS if field in profile})
	user.bio = sanitize_rich_text(user.bio)


def check_can_manage_member(member: str) -> None:
	"""Only a System Manager changes or deletes a System Manager's account."""
	if is_site_administrator(member) and not is_site_administrator():
		frappe.throw(_("Only a System Manager can change this account."), frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
def set_member_roles(member: str, roles: list[str]) -> list[str]:
	"""Make `member`'s LMS roles exactly `roles` and return the roles they now hold.

	Moderators only; a System Manager's roles only by a System Manager. All or nothing:
	one request, one transaction.
	"""
	frappe.only_for(MODERATOR_ROLES)
	if not isinstance(member, str) or member in frappe.STANDARD_USERS or not frappe.db.exists("User", member):
		frappe.throw(_("Member {0} does not exist.").format(member), frappe.DoesNotExistError)
	wanted = set(roles)
	if not wanted <= set(LMS_ROLES):
		frappe.throw(_("You do not have permission to modify this role."), frappe.PermissionError)
	check_can_manage_member(member)

	held = set(Member(member).lms_roles)
	if (Role.EVALUATOR in wanted) != (Role.EVALUATOR in held):
		set_course_evaluator(member, Role.EVALUATOR in wanted)
	others = [Role(role) for role in LMS_ROLES if role != Role.EVALUATOR]
	Member(member).grant(*[role for role in others if role in wanted])
	Member(member).revoke(*[role for role in others if role not in wanted])
	return Member(member).lms_roles


def set_course_evaluator(user: str, enabled: bool) -> None:
	"""Being an evaluator is having a Course Evaluator record, which grants and revokes the role."""
	if not enabled:
		frappe.db.savepoint("remove_evaluator")
		try:
			frappe.delete_doc("Course Evaluator", user)
		except (frappe.DoesNotExistError, frappe.LinkExistsError):
			# Courses, batches or certificates still name them: keep the record as history.
			frappe.db.rollback(save_point="remove_evaluator")
		Member(user).revoke(Role.EVALUATOR)
		# The rollback undid on_trash's move of the default evaluator fields.
		forget_evaluator(user)
		return

	evaluator = frappe.new_doc("Course Evaluator")
	evaluator.evaluator = user
	frappe.db.savepoint("save_evaluator")
	try:
		evaluator.insert()
	except frappe.DuplicateEntryError:
		# The record exists (its name is the evaluator); make sure the role does too.
		frappe.db.rollback(save_point="save_evaluator")
		Member(user).grant(Role.EVALUATOR)


@frappe.whitelist(methods=["POST"])
def delete_member(user: str) -> bool:
	"""Delete a member's account. Moderators only; never yourself, and a System Manager only by a System Manager."""
	frappe.only_for(MODERATOR_ROLES)
	if user in ("Administrator", "Guest", frappe.session.user):
		frappe.throw(_("This user cannot be deleted."), frappe.PermissionError)
	if not frappe.db.exists("User", user):
		frappe.throw(_("User {0} does not exist.").format(user))
	check_can_manage_member(user)
	# nosemgrep: lms-unjustified-ignore-permissions - only_for and check_can_manage_member are the gate; a Moderator holds no User delete DocPerm
	frappe.delete_doc("User", user, ignore_permissions=True)
	frappe.clear_cache(user=user)
	return True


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
