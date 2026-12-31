from typing import TypedDict

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import fmt_money, get_time, getdate, nowtime, to_timedelta

from lms.lms.access.authored import owns
from lms.lms.access.batch import (
	can_change_batch_assessments,
	can_edit_batch,
	can_run_live_classes,
	certifies_batch,
	is_batch_staff,
)
from lms.lms.access.course import can_access_course
from lms.lms.course_details import build_course_cards
from lms.lms.doctype.lms_batch.lms_batch import get_enrollment_close_date, is_enrollment_open
from lms.lms.enrollments.memberships import get_memberships
from lms.lms.people import get_active_graders
from lms.lms.pricing import get_price
from lms.lms.student_view import STAFF_MEMBER_TYPE, batch_learners, hides_enrollment, is_viewing_as_student
from lms.lms.users.public import get_public_instructors, get_public_instructors_of, get_public_user
from lms.lms.utils import answers_as_student, guest_access_required


class BatchCourse(TypedDict):
	course: str
	title: str | None
	has_evaluator: bool
	evaluator: dict | None
	progress: float


class BatchDetails(TypedDict, total=False):
	"""Every key is optional because a batch the caller may not see answers {}."""

	name: str
	title: str
	description: str
	batch_details: str
	batch_details_raw: str | None
	start_date: str
	end_date: str
	start_time: str
	end_time: str
	seat_count: int | None
	published: int
	amount: float | None
	currency: str | None
	enable_country_prices: int
	paid_batch: int
	evaluation_end_date: str | None
	allow_self_enrollment: int
	allow_late_enrollment: int
	last_enrollment_date: str | None
	certification: int
	evaluation: int
	timezone: str
	category: str | None
	zoom_account: str | None
	conferencing_provider: str | None
	google_meet_account: str | None
	video_link: str | None
	meta_image: str | None
	medium: str | None
	instructors: list[dict]
	can_manage: bool
	can_change_instructors: bool
	can_manage_assessments: bool
	can_delete: bool
	can_schedule_classes: bool
	can_certify: bool
	accept_enrollments: bool
	enrollment_closes_on: str | None
	courses: list[BatchCourse]
	assessments: list[dict]
	is_student: bool
	student_count: int
	price: str
	seats_left: int


# nosemgrep: security.guest-whitelisted-method - the batch page's courses; guests only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(list)
@answers_as_student("LMS Batch")
def get_batch_courses(batch: str, student_view: str | None = None) -> list[dict]:
	"""Cards of a readable batch's courses that the caller may read."""
	if not can_view_batch(batch):
		return []

	course_list = frappe.get_all("Batch Course", {"parent": batch}, ["name", "course"], order_by="idx")
	cards = {card["name"]: card for card in build_course_cards([course.course for course in course_list])}
	courses = []
	for course in course_list:
		if details := cards.get(course.course):
			courses.append(details | {"batch_course": course.name})
	return courses


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - published batches, or the caller's own; guests only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(dict)
@answers_as_student("LMS Batch")
def get_batch_details(batch: str, student_view: str | None = None) -> BatchDetails:
	"""The batch page: fields, public instructors, courses, price and the caller's rights; {} if hidden."""
	return build_batch_details(batch)


def can_view_batch(batch: str) -> bool:
	"""Who reads a batch: anyone once it is published, its students, and its staff."""
	published = frappe.get_cached_value("LMS Batch", batch, "published")
	if published is None:
		return False
	if published:
		return True
	if frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": frappe.session.user}):
		return True
	return is_batch_staff(batch)


def _visible_courses(batch: str, can_manage: bool) -> list[BatchCourse]:
	"""The batch's courses the caller may see, in order, with who evaluates them and their progress."""
	courses = frappe.get_all("Batch Course", {"parent": batch}, ["course", "title"], order_by="idx")
	grader = next(iter(get_active_graders(None, batch)), None)
	evaluator = get_public_user(grader)
	visible = [row for row in courses if can_manage or can_access_course(row.course)]
	memberships = get_memberships([course.course for course in visible])
	for course in visible:
		course.has_evaluator = bool(grader)
		course.evaluator = evaluator
		course.progress = memberships.get(course.course, {}).get("progress") or 0
	return visible


def get_staff_rights(batch: str, as_staff: bool) -> dict[str, bool]:
	"""The caller's rights on the batch page. Anyone in the batch's People manages it;
	only editors change it. None while staff view the batch as a student."""
	can_manage = as_staff and is_batch_staff(batch)
	instructs = as_staff and can_edit_batch(batch)
	if instructs:
		instructs = frappe.has_permission("LMS Batch", "write")
	can_certify = as_staff and certifies_batch(batch)
	if can_certify:
		can_certify = frappe.has_permission("LMS Certificate", "create")
	# The rule LMSBatch.schedule_live_class applies.
	can_create_classes = frappe.has_permission("LMS Live Class", "create")
	return {
		"can_manage": can_manage,
		"can_change_instructors": instructs,
		"can_manage_assessments": can_manage and can_change_batch_assessments(batch),
		"can_delete": as_staff and owns("LMS Batch", batch),
		"can_schedule_classes": as_staff and can_run_live_classes(batch) and can_create_classes,
		"can_certify": can_certify,
	}


def build_batch_details(batch: str) -> BatchDetails:
	"""The batch page: fields, public instructors, courses, price and the caller's rights; {} if hidden."""
	if not can_view_batch(batch):
		return {}

	rights = get_staff_rights(batch, as_staff=not is_viewing_as_student("LMS Batch", batch))
	can_manage = rights["can_manage"]
	is_student_enrolled = bool(
		frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": frappe.session.user})
	) and not hides_enrollment("LMS Batch", batch)

	batch_details = frappe.db.get_value(
		"LMS Batch",
		batch,
		[
			"name",
			"title",
			"description",
			"batch_details",
			"batch_details_raw",
			"start_date",
			"end_date",
			"start_time",
			"end_time",
			"seat_count",
			"published",
			"amount",
			"currency",
			"enable_country_prices",
			"paid_batch",
			"evaluation_end_date",
			"allow_self_enrollment",
			"allow_late_enrollment",
			"last_enrollment_date",
			"certification",
			"evaluation",
			"timezone",
			"category",
			"zoom_account",
			"conferencing_provider",
			"google_meet_account",
			"video_link",
			"meta_image",
			"medium",
		],
		as_dict=True,
	)

	if not can_manage:
		# Only the staff who schedule classes need the conferencing accounts.
		batch_details.zoom_account = batch_details.google_meet_account = None
	batch_details.instructors = get_public_instructors("LMS Batch", batch)
	batch_details.update(rights)
	batch_details.accept_enrollments = batch_details.start_date > getdate()

	if (
		not batch_details.accept_enrollments
		and batch_details.start_date == getdate()
		and get_time(batch_details.start_time) > get_time(nowtime())
	):
		batch_details.accept_enrollments = True
	set_late_enrollment(batch_details)

	batch_details.courses = _visible_courses(batch, can_manage)
	batch_details.assessments = []
	if can_manage or is_student_enrolled:
		batch_details.assessments = frappe.get_all(
			"LMS Assessment", {"parent": batch}, ["assessment_name", "assessment_type"], order_by="idx"
		)

	batch_details.is_student = is_student_enrolled
	batch_details.student_count = frappe.db.count("LMS Batch Enrollment", batch_learners(batch))

	if batch_details.paid_batch and (
		batch_details.start_date >= getdate() or batch_details.accept_enrollments
	):
		batch_details.amount, batch_details.currency = get_price(
			"LMS Batch",
			batch_details.name,
			batch_details.amount,
			batch_details.currency,
			batch_details.enable_country_prices,
		)
		batch_details.price = fmt_money(batch_details.amount, 0, batch_details.currency)

	if batch_details.seat_count:
		batch_details.seats_left = batch_details.seat_count - batch_details.student_count

	return batch_details


def set_late_enrollment(batch: frappe._dict) -> None:
	"""A started batch with late enrolment still open takes learners, and says until when."""
	started = getdate(batch.start_date) < getdate() or bool(batch.start_time and has_started_today(batch))
	if not (started and batch.allow_late_enrollment and is_enrollment_open(batch)):
		return
	batch.accept_enrollments = True
	batch.enrollment_closes_on = get_enrollment_close_date(batch)


# What a batch card shows. Every list that draws batch cards reads these.
BATCH_CARD_FIELDS = [
	"name",
	"title",
	"description",
	"seat_count",
	"paid_batch",
	"amount",
	"currency",
	"enable_country_prices",
	"start_date",
	"end_date",
	"start_time",
	"end_time",
	"timezone",
	"published",
	"category",
	"certification",
	"medium",
	"allow_late_enrollment",
	"last_enrollment_date",
]


def has_started_today(batch: frappe._dict) -> bool:
	"""Whether a batch dated today has already begun.

	Compared as times rather than as strings. `start_time` comes back from the
	database as a timedelta, and `str()` renders a single-digit hour without a
	leading zero. That sorted "9:00:00" above "14:30:00", so a batch that began
	at nine that morning still counted as upcoming at half past two.
	"""
	if getdate(batch.start_date) != getdate():
		return False
	return to_timedelta(str(batch.start_time)) < to_timedelta(nowtime())


def get_batch_card_details(batches: list) -> list:
	names = [batch.name for batch in batches]
	enrolled = get_enrolled_batches(names)
	instructors = get_public_instructors_of("LMS Batch", names)
	learner_counts = get_learner_counts(names)
	for batch in batches:
		batch.instructors = instructors.get(batch.name, [])
		batch.is_enrolled = batch.name in enrolled
		students_count = learner_counts.get(batch.name, 0)

		if batch.seat_count:
			batch.seats_left = batch.seat_count - students_count

		set_late_enrollment(batch)
		if batch.paid_batch and (batch.start_date >= getdate() or batch.get("enrollment_closes_on")):
			batch.amount, batch.currency = get_price(
				"LMS Batch", batch.name, batch.amount, batch.currency, batch.enable_country_prices
			)
			batch.price = fmt_money(batch.amount, 0, batch.currency)

	return batches


def get_learner_counts(batches: list[str]) -> dict[str, int]:
	"""How many learners, not staff previewing it, each of `batches` has."""
	if not batches:
		return {}
	rows = frappe.get_all(
		"LMS Batch Enrollment",
		filters={"batch": ["in", batches], "member_type": ["!=", STAFF_MEMBER_TYPE]},
		fields=["batch", {"COUNT": "*", "as": "count"}],
		group_by="batch",
	)
	return {row.batch: row.count for row in rows}


def get_enrolled_batches(batches: list) -> set:
	"""Which of `batches` the current user is enrolled in."""
	if frappe.session.user == "Guest" or not batches:
		return set()
	return set(
		frappe.get_all(
			"LMS Batch Enrollment",
			{"member": frappe.session.user, "batch": ["in", batches]},
			pluck="batch",
		)
	)
