import json
from typing import TYPE_CHECKING, Any

import frappe
from frappe.utils import add_days, getdate, now, now_datetime

from lms.demo import phishing
from lms.lms.roles import Member, get_user_by_email
from lms.lms.telemetry import (
	DEMO_BATCH_KEY,
	DEMO_COURSE_KEY,
	LEGACY_DEMO_COURSE_TITLE,
	LEGACY_DEMO_QUIZ_TITLE,
	demo_batch,
)
from lms.lms.users.signup import create_user

if TYPE_CHECKING:
	from lms.lms.doctype.lms_batch.lms_batch import LMSBatch
	from lms.lms.doctype.lms_course.lms_course import LMSCourse
	from lms.lms.doctype.lms_enrollment.lms_enrollment import LMSEnrollment


def create_demo_data(setup_args: dict | None = None) -> None:
	# Sample content, not the site's own: kept out of product telemetry.
	frappe.flags.in_lms_demo = True
	user = frappe.session.user
	frappe.db.savepoint("lms_demo_data")
	try:
		_create_demo_data(admin_of(setup_args, user))
	except Exception:
		# Sample content is a nice-to-have; a site whose setup just finished must not fail
		# on it, and half a course is worse than none.
		frappe.db.rollback(save_point="lms_demo_data")
		# The rollback leaves the cached defaults naming a course and batch that are gone.
		frappe.db.set_default(DEMO_COURSE_KEY, None)
		frappe.db.set_default(DEMO_BATCH_KEY, None)
		frappe.log_error(title="Demo course could not be created")
	finally:
		frappe.flags.in_lms_demo = False
		# The rest of the request, often the owner's login, must not go on as a sample learner.
		frappe.session.user = user


def admin_of(setup_args: dict | None, fallback: str) -> str:
	"""The person who finished setup. The wizard runs its hooks before it signs them in, so the
	session is still Administrator's; the email they gave names them."""
	email = ((setup_args or {}).get("email") or "").strip().lower()
	return (email and frappe.db.get_value("User", {"email": email}, "name")) or fallback


def _create_demo_data(admin: str) -> None:
	"""An example AI course and a batch around it, both taught by the admin so they can open,
	change and run them, with sample learners at every stage."""
	learners = [_create_learner(spec) for spec in phishing.LEARNERS]
	# The category's name is its key, so a second setup finds it there and moves on.
	# nosemgrep: lms-unjustified-ignore-permissions - sample content written by setup or removed by a Moderator, not by a user acting on their own records
	frappe.get_doc({"doctype": "LMS Category", "category": phishing.CATEGORY}).insert(
		ignore_permissions=True, ignore_if_duplicate=True
	)
	course = create_course(admin)
	for spec, member in zip(phishing.LEARNERS, learners, strict=True):
		enroll(course.name, member)
		play(course.name, member, spec)
	create_batch(course.name, admin, learners)
	frappe.db.set_single_value("LMS Settings", "demo_data_present", 1)


def _create_learner(spec: dict) -> str:
	# nosemgrep: lms-unjustified-ignore-permissions - sample content written by setup or removed by a Moderator, not by a user acting on their own records
	return create_user(
		email=spec["email"],
		first_name=spec["first_name"],
		last_name=spec["last_name"],
		user_image=spec.get("image"),
		ignore_permissions=True,
	).name


def clear_demo_data() -> None:
	"""Remove the example course and batch, their sample learners and everything those learners did."""
	from lms.lms.ai.course_plan import delete_quiz

	batch = demo_batch()
	if batch and frappe.db.exists("LMS Batch", batch):
		# nosemgrep: lms-unjustified-ignore-permissions - sample content written by setup or removed by a Moderator, not by a user acting on their own records
		frappe.delete_doc("LMS Batch", batch, ignore_permissions=True, force=True)
	legacy = frappe.get_all("LMS Course", {"title": LEGACY_DEMO_COURSE_TITLE}, pluck="name")
	for course in {frappe.db.get_default(DEMO_COURSE_KEY), *legacy} - {None, ""}:
		if not frappe.db.exists("LMS Course", course):
			continue
		quizzes = frappe.get_all("LMS Quiz", {"drafted_for_course": course}, pluck="name")
		frappe.db.delete("LMS Quiz Submission", {"quiz": ["in", quizzes or [""]]})
		frappe.db.delete("LMS Lesson Evidence", {"course": course})
		# nosemgrep: lms-unjustified-ignore-permissions - sample content written by setup or removed by a Moderator, not by a user acting on their own records
		frappe.delete_doc("LMS Course", course, ignore_permissions=True, force=True)
		for quiz in quizzes:
			delete_quiz(quiz)
	for quiz in frappe.get_all("LMS Quiz", {"title": LEGACY_DEMO_QUIZ_TITLE}, pluck="name"):
		# nosemgrep: lms-unjustified-ignore-permissions - sample content written by setup or removed by a Moderator, not by a user acting on their own records
		frappe.delete_doc("LMS Quiz", quiz, ignore_permissions=True, force=True)
	for email in [spec["email"] for spec in phishing.LEARNERS] + LEGACY_USERS:
		# A real account that took a sample address holds more than the learner role.
		if (user := get_user_by_email(email)) and Member(user).is_learner_only:
			# nosemgrep: lms-unjustified-ignore-permissions - sample content written by setup or removed by a Moderator, not by a user acting on their own records
			frappe.delete_doc("User", user, ignore_permissions=True, force=True)
	used = frappe.db.exists("LMS Course", {"category": phishing.CATEGORY}) or frappe.db.exists(
		"LMS Batch", {"category": phishing.CATEGORY}
	)
	if not used and frappe.db.exists("LMS Category", phishing.CATEGORY):
		# nosemgrep: lms-unjustified-ignore-permissions - sample content written by setup or removed by a Moderator, not by a user acting on their own records
		frappe.delete_doc("LMS Category", phishing.CATEGORY, ignore_permissions=True, force=True)
	frappe.db.set_default(DEMO_COURSE_KEY, None)
	frappe.db.set_default(DEMO_BATCH_KEY, None)
	frappe.db.set_single_value("LMS Settings", "demo_data_present", 0)


# Sites set up before the example became an AI course have these.
LEGACY_USERS = ["ash@ipp.com", "john.doe@example.com", "jane.smith@example.com", "jannat@example.com"]


# The course


def create_course(admin: str) -> "LMSCourse":
	existing = frappe.db.get_default(DEMO_COURSE_KEY)
	if existing and frappe.db.exists("LMS Course", existing):
		return frappe.get_doc("LMS Course", existing)

	from lms.lms.ai import course_plan

	name = course_plan.create(phishing.TITLE, "Help people spot phishing emails and calls, and report them.")
	frappe.db.set_default(DEMO_COURSE_KEY, name)
	course = frappe.get_doc("LMS Course", name)
	course.update({**phishing.SETTINGS, "category": phishing.CATEGORY})
	course.set("instructors", [{"instructor": admin}])
	# nosemgrep: lms-unjustified-ignore-permissions - sample content written by setup or removed by a Moderator, not by a user acting on their own records
	course.save(ignore_permissions=True)

	course_plan.apply_plan(name, phishing.PLAN)
	add_intro_lesson(name)

	course.reload()
	# The intro lesson takes a couple of minutes to read; the plan counted only its own lessons.
	course.update({"published": 1, "published_on": now(), "estimated_minutes": course.estimated_minutes + 2})
	# nosemgrep: lms-unjustified-ignore-permissions - sample content written by setup or removed by a Moderator, not by a user acting on their own records
	course.save(ignore_permissions=True)
	return course


def add_intro_lesson(course: str) -> None:
	"""A lesson written by hand, first in the chapter the plan made."""
	chapter = frappe.get_doc("Course Chapter", {"course": course})
	content = {
		"time": int(now_datetime().timestamp() * 1000),
		"blocks": [{"id": frappe.generate_hash(length=10), **block} for block in phishing.INTRO_BLOCKS],
		"version": "2.29.0",
	}
	# nosemgrep: lms-unjustified-ignore-permissions - sample content written by setup or removed by a Moderator, not by a user acting on their own records
	lesson = frappe.get_doc(
		{
			"doctype": "Course Lesson",
			"title": phishing.INTRO_TITLE,
			"chapter": chapter.name,
			"course": course,
			"content": json.dumps(content),
		}
	).insert(ignore_permissions=True)
	chapter.lessons.insert(0, frappe._dict(lesson=lesson.name))
	rows = [{"lesson": row.lesson} for row in chapter.lessons]
	chapter.set("lessons", rows)
	# nosemgrep: lms-unjustified-ignore-permissions - sample content written by setup or removed by a Moderator, not by a user acting on their own records
	chapter.save(ignore_permissions=True)


# Sample learners


def enroll(course: str, member: str) -> None:
	if frappe.db.exists("LMS Enrollment", {"course": course, "member": member}):
		return
	# nosemgrep: lms-unjustified-ignore-permissions - sample content written by setup or removed by a Moderator, not by a user acting on their own records
	frappe.get_doc({"doctype": "LMS Enrollment", "course": course, "member": member}).insert(
		ignore_permissions=True
	)


def play(course: str, member: str, spec: dict) -> None:
	"""Take the course as this learner, as far as `spec` says, the way they would in the app."""
	from lms.lms.ai import learner

	lessons = [row.name for row in learner.Outline(course).lessons]
	done = len(lessons) if spec["done"] == "all" else spec["done"]
	caller = frappe.session.user
	# nosemgrep: frappe-setuser - sample progress is recorded as the learner it belongs to; put back in finally
	frappe.set_user(member)
	try:
		if done == len(lessons):
			frappe.db.set_value(
				"LMS Enrollment", {"course": course, "member": member}, "acknowledged_on", now_datetime()
			)
		for lesson in lessons[:done]:
			_finish_lesson(course, lesson, spec)
		if spec.get("ideas") and done < len(lessons):
			_start_lumi(course, lessons[done], spec["ideas"])
		if done:
			from lms.lms.ai import course_learning

			course_learning.refresh_enrollment(course_learning.get_enrollment(course).name)
	finally:
		# nosemgrep: frappe-setuser - restores the caller after the sample learner's progress
		frappe.set_user(caller)


def _finish_lesson(course: str, lesson: str, spec: dict) -> None:
	from lms.lms.ai import course_learning, learner
	from lms.lms.lessons.completion import save_progress

	kind = learner.lesson_kind(lesson)
	enrollment = course_learning.get_enrollment(course)
	if kind == "lumi":
		_save(enrollment, lesson, kind, status="Graded", idea_state=_ideas(lesson, None))
		return
	if kind == "scenario":
		choices = learner.ai_block(lesson, "scenario").get("choices") or []
		choice = choices[spec["scenario"]]
		_save(
			enrollment,
			lesson,
			kind,
			status="Graded",
			score=100 if choice["correct"] else 0,
			passed=int(choice["correct"]),
			response={"choice": spec["scenario"]},
			feedback=choice["explanation"],
		)
		return
	if kind == "roleplay":
		result = phishing.ROLEPLAY_RESULTS["pass" if spec["roleplay"] >= 70 else "fail"]
		_save(
			enrollment,
			lesson,
			kind,
			status="Graded",
			score=spec["roleplay"],
			passed=int(spec["roleplay"] >= 70),
			criteria=json.dumps(result["criteria"]),
			feedback=result["feedback"],
			response={"transcript": result.get("transcript") or []},
		)
		return
	if quiz := learner.Outline(course).quiz(lesson):
		_submit_quiz(course, quiz, spec["quiz"])
	save_progress(lesson, course)


def _save(enrollment: "LMSEnrollment", lesson: str, kind: str, **values: Any) -> None:
	from lms.lms.ai import course_learning

	evidence = course_learning._save_evidence(enrollment, lesson, kind, **values)
	if evidence.status == "Graded":
		course_learning._lesson_finished(evidence)


def _start_lumi(course: str, lesson: str, confirmed: int) -> None:
	from lms.lms.ai import course_learning

	enrollment = course_learning.get_enrollment(course)
	_save(enrollment, lesson, "lumi", status="Recorded", passed=0, idea_state=_ideas(lesson, confirmed))


def _ideas(lesson: str, confirmed: int | None) -> str:
	"""Key ideas ticked off as Lumi would: the first `confirmed` of them, or all."""
	from lms.lms.ai import learner

	count = len(learner.ai_block(lesson, "lumi").get("points") or [])
	ticked = range(count if confirmed is None else confirmed)
	return json.dumps({str(idea): {"confirmed": True} for idea in ticked})


def _submit_quiz(course: str, quiz: str, right: int) -> None:
	"""The learner's attempt at the check: the first `right` questions right, the rest wrong."""
	limit = frappe.db.get_value("LMS Quiz", quiz, "limit_questions_to") or None
	questions = frappe.get_all(
		"LMS Quiz Question", filters={"parent": quiz}, pluck="question", order_by="idx asc", limit=limit
	)
	rows = []
	for index, question in enumerate(questions):
		doc = frappe.get_doc("LMS Question", question)
		correct = index < right
		options = [i for i in range(1, 11) if doc.get(f"option_{i}")]
		pick = next(i for i in options if bool(doc.get(f"is_correct_{i}")) == correct)
		rows.append(
			{
				"question_name": question,
				"question": doc.question,
				"answer": doc.get(f"option_{pick}"),
				"is_correct": int(correct),
				"marks": int(correct),
				"marks_out_of": 1,
			}
		)
	# nosemgrep: lms-unjustified-ignore-permissions - sample content written by setup or removed by a Moderator, not by a user acting on their own records
	frappe.get_doc(
		{
			"doctype": "LMS Quiz Submission",
			"quiz": quiz,
			"course": course,
			"member": frappe.session.user,
			"result": rows,
			"score": 0,
			"score_out_of": len(rows),
			"percentage": 0,
			"passing_percentage": frappe.db.get_value("LMS Quiz", quiz, "passing_percentage"),
		}
	).insert(ignore_permissions=True)


# The batch


def create_batch(course: str, admin: str, learners: list[str]) -> "LMSBatch":
	existing = demo_batch()
	if existing and frappe.db.exists("LMS Batch", existing):
		return frappe.get_doc("LMS Batch", existing)

	start = add_days(getdate(), -7)
	# nosemgrep: lms-unjustified-ignore-permissions - sample content written by setup or removed by a Moderator, not by a user acting on their own records
	batch = frappe.get_doc(
		{
			"doctype": "LMS Batch",
			"title": phishing.BATCH_TITLE,
			"category": phishing.CATEGORY,
			"description": phishing.BATCH_DESCRIPTION,
			"batch_details": f"<p>{phishing.BATCH_DESCRIPTION}</p>",
			"start_date": start,
			"end_date": add_days(start, 28),
			"start_time": "10:00:00",
			"end_time": "11:00:00",
			"timezone": frappe.utils.get_system_timezone(),
			"seat_count": 20,
			"published": 1,
			# Sample content: publishing it must not email every user on the site.
			"notification_sent": 1,
			"instructors": [{"instructor": admin}],
			"courses": [{"course": course}],
		}
	).insert(ignore_permissions=True)
	frappe.db.set_default(DEMO_BATCH_KEY, batch.name)
	for member in learners:
		# nosemgrep: lms-unjustified-ignore-permissions - sample content written by setup or removed by a Moderator, not by a user acting on their own records
		frappe.get_doc(
			{
				"doctype": "LMS Batch Enrollment",
				"member": member,
				"batch": batch.name,
				# Sample learners: no confirmation mail from the site's email account.
				"confirmation_email_sent": 1,
			}
		).insert(ignore_permissions=True)
	return batch
