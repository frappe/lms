from datetime import date, timedelta

import frappe
from frappe import _
from frappe.utils import getdate

from lms.lms.learner_access import get_readable_list
from lms.lms.learner_methods import allow_learners
from lms.lms.roles import LMS_ROLES, Member
from lms.lms.student_view import STAFF_MEMBER_TYPE
from lms.lms.users.public import hide_user_emails

PROFILE_FIELDS = [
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
]
ACTIVITY_DOCTYPES = (
	"LMS Course Progress",
	"LMS Quiz Submission",
	"LMS Assignment Submission",
	"LMS Programming Exercise Submission",
)


@allow_learners
@frappe.whitelist(methods=["GET"])
def get_profile_details(username: str) -> dict:
	"""A user's public profile by username, with their roles: every role for yourself
	or a Moderator, LMS roles for anyone else. Your own profile always; others need an
	LMS role. Another user's email is never sent."""
	username = username.strip()
	if not username:
		frappe.throw(_("Username is required."))

	details = frappe.db.get_value("User", {"username": username}, PROFILE_FIELDS, as_dict=True)
	# Users made in Desk or by another app may hold no LMS role and still open their
	# own profile. The refusal comes before not-found so a caller without a role
	# can't tell the two apart to enumerate usernames.
	is_own_profile = bool(details) and details.name == frappe.session.user
	if not is_own_profile and not Member().has_lms_role:
		frappe.throw(
			_("User does not have permission to access this user's profile details."), frappe.PermissionError
		)
	if not details:
		frappe.throw(_("User {0} not found").format(username), frappe.DoesNotExistError)

	roles = Member(details.name).roles
	if not is_own_profile and not Member().is_moderator:
		roles = roles & set(LMS_ROLES)
	details.roles = sorted(roles)
	hide_user_emails([details], "name")
	return details


@allow_learners
@frappe.whitelist(methods=["GET"])
def get_badges(username: str) -> list[dict]:
	"""Badges awarded to the user with `username`. Callers need an LMS role."""
	if not Member().has_lms_role:
		frappe.throw(_("You do not have permission to access badges."), frappe.PermissionError)

	# email-ids: by username only, so a user ID (an email) can't be tested for an account.
	member = frappe.db.get_value("User", {"username": username}, "name")
	if not member:
		return []

	badges = frappe.get_all(
		"LMS Badge Assignment",
		{"member": member},
		["name", "member", "badge", "badge_image", "badge_description", "issued_on"],
	)
	return hide_user_emails(badges, "member")


@allow_learners
@frappe.whitelist(methods=["GET"])
def get_user_certificates(username: str) -> list[dict]:
	"""The certificates of the user with `username` that the caller may read; callers need an
	LMS role, except for their own. Learners may not read or filter on `member`, so the
	user's certificates are found first."""
	member = frappe.db.get_value("User", {"username": username}, "name")
	if member != frappe.session.user and not Member().has_lms_role:
		frappe.throw(_("You do not have permission to access certificates."), frappe.PermissionError)
	if not member:
		return []

	fields = ["name", "course_title", "batch_title", "issue_date", "template"]
	# Published certificates are public, but the list hook keeps them out of staff lists.
	published = frappe.get_all("LMS Certificate", {"member": member, "published": 1}, fields)
	unpublished = frappe.get_all("LMS Certificate", {"member": member, "published": 0}, pluck="name")
	# Learners hold no read DocPerm and go by the list hook; any other role needs one.
	if not Member().is_learner_only and not frappe.has_permission("LMS Certificate", "read"):
		return published
	return published + get_readable_list(
		"LMS Certificate", filters={"name": ["in", unpublished]}, fields=fields
	)


@allow_learners
@frappe.whitelist(methods=["GET"])
def get_streak_info() -> dict[str, int]:
	"""Your current and longest streak of weekdays with learning activity."""
	all_dates = fetch_activity_dates(frappe.session.user)
	streak, longest_streak = calculate_streaks(all_dates)
	return {
		"current_streak": calculate_current_streak(all_dates, streak),
		"longest_streak": longest_streak,
	}


def fetch_activity_dates(user: str) -> list[date]:
	all_dates = []
	for doctype in ACTIVITY_DOCTYPES:
		all_dates.extend(frappe.get_all(doctype, {"member": user}, pluck="creation"))
	all_dates.extend(get_ai_lesson_activity_dates(user))
	return sorted({getdate(day) for day in all_dates})


def get_ai_lesson_activity_dates(user: str) -> list:
	"""A lesson with Lumi or a role-play is a day of learning before the lesson is complete. One row
	stands for a lesson and is reused on a retry, so its last touch is the day that counts; the
	course authors' own student view is not learning."""
	staff = frappe.get_all("LMS Enrollment", {"member": user, "member_type": STAFF_MEMBER_TYPE}, pluck="name")
	filters = {"member": user}
	if staff:
		filters["enrollment"] = ["not in", staff]
	return frappe.get_all("LMS Lesson Evidence", filters, pluck="modified")


def is_weekend(day: date) -> bool:
	return day.weekday() in (5, 6)


def calculate_streaks(all_dates: list[date]) -> tuple[int, int]:
	"""The streak ending on the last date and the longest streak. Weekends neither count nor break one."""
	streak = 0
	longest_streak = 0
	previous_day = None

	for day in all_dates:
		if is_weekend(day):
			continue
		if previous_day:
			expected = previous_day + timedelta(days=1)
			while is_weekend(expected):
				expected += timedelta(days=1)
			streak = streak + 1 if day == expected else 1
		else:
			streak = 1
		longest_streak = max(longest_streak, streak)
		previous_day = day

	return streak, longest_streak


def calculate_current_streak(all_dates: list[date], streak: int) -> int:
	"""`streak` if the last activity was on the last weekday or the one before, else 0."""
	weekdays = [day for day in all_dates if not is_weekend(day)]
	last_weekday = previous_weekday(getdate() + timedelta(days=1))
	if weekdays and weekdays[-1] >= previous_weekday(last_weekday):
		return streak
	return 0


def previous_weekday(day: date) -> date:
	day -= timedelta(days=1)
	while is_weekend(day):
		day -= timedelta(days=1)
	return day
