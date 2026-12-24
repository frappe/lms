from typing import TypedDict

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import today

from lms.demo.demo_data import clear_demo_data as clear
from lms.lms.roles import MODERATOR_ROLES, Member
from lms.lms.telemetry import own_courses

# What the admin who answers setup is given, so they can create courses and batches.
SETUP_ROLES = ("Moderator", "LMS Instructor")


# The goal an admin picks in setup.
FIRST_GOAL = "lms_first_goal"
# The choices the setup page offers, as `setupQuestions.js` names them.
FIRST_GOALS = (
	"Publish my first course",
	"Onboard my existing learners",
	"Award my first certificate",
	"Launch a paid course",
	"Just exploring",
)


class SetupState(TypedDict, total=False):
	"""Setup still to run answers needs_setup and setup_url; a finished one the rest."""

	needs_setup: bool
	setup_url: str
	needs_password: bool
	needs_questions: bool
	first_goal: str | None
	can_send_email: bool


@frappe.whitelist(methods=["GET"])
def get_setup_state() -> SetupState:
	"""Whether to send this admin to setup, and the goal they picked there."""
	frappe.only_for(MODERATOR_ROLES)

	if not frappe.is_setup_complete():
		from frappe.desk.page.setup_wizard.setup_wizard import get_setup_wizard_url

		return {"needs_setup": True, "setup_url": get_setup_wizard_url()}

	asked = frappe.db.get_single_value("LMS Settings", "persona_captured")
	has_courses = frappe.db.count("LMS Course", own_courses())
	needs_password = needs_password_setup()
	needs_questions = not asked and not has_courses
	return {
		"needs_setup": needs_password or needs_questions,
		"needs_password": needs_password,
		"needs_questions": needs_questions,
		"first_goal": frappe.db.get_default(FIRST_GOAL),
		"can_send_email": can_send_email(),
	}


def needs_password_setup(user: str | None = None) -> bool:
	"""A Frappe Cloud site owner arrives signed in but with no password, and the setup flow asks
	for one first. Frappe's own check skips Frappe Cloud v2 and sites with email login links,
	which is every trial site, so Learning asks wherever a password can be used to sign in."""
	from frappe.utils.password import has_password

	user = user or frappe.session.user
	if user in ("Administrator", "Guest") or has_password(user):
		return False
	# Only the site owner answers setup. Anyone else without a password, such as a learner
	# signed in by an email link, sets one through a reset link sent to their email.
	if not Member(user).is_site_administrator:
		return False
	if frappe.get_system_settings("disable_user_pass_login"):
		return False
	if frappe.db.get_single_value("LDAP Settings", "enabled"):
		return False
	return not frappe.db.exists(
		"User Social Login",
		{"parenttype": "User", "parent": user, "provider": ["!=", "frappe"], "userid": ["is", "set"]},
	)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=5, seconds=60)
def set_first_password(new_password: str) -> None:
	"""Frappe's set_first_password with Learning's check, so the framework's password step saves
	on the sites Frappe's own check skips. hooks.py points the framework's method here."""
	from frappe.core.doctype.user.user import handle_password_test_fail, test_password_strength
	from frappe.utils.password import update_password

	try:
		from frappe.utils.password import MAX_PASSWORD_SIZE
	except ImportError:
		from frappe.auth import MAX_PASSWORD_SIZE

	if frappe.request and frappe.get_request_header("Authorization"):
		frappe.throw(_("Set your first password from a signed-in browser."), frappe.PermissionError)
	if not new_password or not new_password.strip():
		frappe.throw(_("Enter a password."), title=_("Invalid Password"))
	if len(new_password) > MAX_PASSWORD_SIZE:
		frappe.throw(_("{0} size exceeded the maximum allowed size.").format(_("New Password")))
	if not needs_password_setup():
		frappe.throw(_("You already have a password. Change it from your settings."), frappe.PermissionError)
	user = frappe.get_doc("User", frappe.session.user)
	feedback = test_password_strength(
		new_password,
		user_data=(user.first_name, user.middle_name, user.last_name, user.email, user.birth_date),
	)
	if feedback and not feedback.get("feedback", {}).get("password_policy_validation_passed", False):
		handle_password_test_fail(feedback)
	update_password(user.name, new_password, logout_all_sessions=False)
	frappe.db.set_value("User", user.name, {"last_password_reset_date": today(), "reset_password_key": ""})


def can_send_email() -> bool:
	from frappe.email.doctype.email_account.email_account import EmailAccount

	return bool(EmailAccount.find_default_outgoing())


@frappe.whitelist(methods=["POST"])
def save_brand(name: str, logo: str | None = None) -> None:
	"""The name and logo from setup, kept where Brand settings keeps them. Setup is for a System
	Manager, and a new site's owner is not a Website Manager, the only role that may write them."""
	frappe.only_for("System Manager")
	name = (name or "").strip()
	if not name:
		frappe.throw(_("Enter your organization's name."))
	settings = frappe.get_single("Website Settings")
	# The logo the site already shows was prefilled, and may be an asset path with no File.
	current = {settings.banner_image, settings.app_logo} - {None, ""}
	if logo and logo not in current and not frappe.db.exists("File", {"file_url": logo}):
		frappe.throw(_("Upload the logo again."))
	# The logo is the browser tab's icon too, unless the site chose a favicon of its own.
	if not settings.favicon or settings.favicon == settings.app_logo:
		settings.favicon = logo or None
	settings.app_name = name
	settings.banner_image = logo or None
	settings.app_logo = logo or None
	# nosemgrep: lms-unjustified-ignore-permissions - only_for("System Manager") above; Website Settings is Website Manager only
	settings.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def save_setup(first_goal: str | None = None) -> None:
	"""Mark setup as answered, keep the goal for the checklist, and give the admin the LMS
	roles that build courses, which a site owner otherwise lacks. Skipping setup ends here too."""
	frappe.only_for("System Manager")
	if first_goal and first_goal not in FIRST_GOALS:
		frappe.throw(_("Pick one of the goals shown in setup."))
	if missing := set(SETUP_ROLES) - set(frappe.get_roles()):
		frappe.get_doc("User", frappe.session.user).add_roles(*missing)
	if first_goal:
		frappe.db.set_default(FIRST_GOAL, first_goal)
	frappe.db.set_single_value("LMS Settings", "persona_captured", 1)


@frappe.whitelist(methods=["POST"])
def capture_user_persona(responses: str) -> dict:
	"""Send the setup answers to Frappe and mark them asked once Frappe keeps them. System Managers only."""
	frappe.only_for("System Manager")
	response = frappe.integrations.utils.make_post_request(
		"https://school.frappe.io/api/method/capture-persona",
		data={"response": frappe.as_json(frappe.parse_json(responses), indent=None)},
	)
	if (response.get("message") or {}).get("name"):
		frappe.db.set_single_value("LMS Settings", "persona_captured", True)
	return response


@frappe.whitelist(methods=["POST"])
def clear_demo_data() -> None:
	"""Remove the example course, batch and sample learners setup created. Moderators only."""
	frappe.only_for(MODERATOR_ROLES)
	if not frappe.db.get_single_value("LMS Settings", "demo_data_present"):
		frappe.throw(_("This site has no demo data to clear."))

	clear()
