import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import escape_html, get_url
from frappe.utils.change_log import get_versions

from lms.lms.day1_email import on_frappe_cloud
from lms.lms.html_sanitizer import sanitize_rich_text
from lms.lms.onboarding import can_send_email
from lms.lms.utils import has_message, prepare_inline_images

SUPPORT_EMAIL = "support@frappe.io"
MAX_ISSUE_LENGTH = 100_000


def is_local_site() -> bool:
	"""Local benches write the same Frappe Cloud config, so a localhost site never emails support."""
	site = frappe.local.site
	return site == "localhost" or site.endswith(".localhost")


@frappe.whitelist(methods=["GET"])
def can_email_support() -> bool:
	"""Whether a trial admin's issue can be emailed to Frappe support from this site."""
	frappe.only_for("System Manager")
	return on_frappe_cloud() and not is_local_site() and can_send_email()


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=5, seconds=60 * 60, user_based=True)
def email_support(issue: str) -> None:
	"""Email Frappe support what went wrong, as rich text with its screenshots inline,
	followed by the site details, replying to the admin."""
	if not can_email_support():
		frappe.throw(_("This site cannot email Frappe support."), frappe.PermissionError)
	if not isinstance(issue, str) or not has_message(issue):
		frappe.throw(_("Describe what went wrong."))
	if len(issue) > MAX_ISSUE_LENGTH:
		frappe.throw(_("This message is too long. Please shorten it."))

	# Screenshots are private uploads, so they travel inside the email rather than as links.
	body, inline_images = prepare_inline_images(sanitize_rich_text(issue))
	frappe.sendmail(
		recipients=[SUPPORT_EMAIL],
		reply_to=frappe.db.get_value("User", frappe.session.user, "email"),
		subject=_("Learning trial issue on {0}").format(frappe.local.site),
		content=body + get_site_details(),
		inline_images=inline_images,
	)


def get_site_details() -> str:
	user = frappe.db.get_value("User", frappe.session.user, ["full_name", "email"], as_dict=True)
	details = {
		_("Site"): frappe.local.site,
		_("URL"): get_url(),
		_("Frappe Cloud team"): frappe.conf.get("fc_team") or "-",
		_("Reported by"): f"{user.full_name} <{user.email}>",
		**{app["title"]: app["version"] for app in get_versions().values()},
	}
	rows = "".join(
		f"<tr><td>{escape_html(label)}</td><td>{escape_html(str(value))}</td></tr>"
		for label, value in details.items()
	)
	return f"<hr><table>{rows}</table>"
