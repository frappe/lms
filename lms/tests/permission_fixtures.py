import frappe
import frappe.client
from frappe.utils import add_days, getdate, nowdate

from lms.tests.permission_rules import INSTRUCTOR_ONLY, SELF, UNIQUE, Scenario
from lms.tests.test_helpers import BaseTestUtils


class PermissionMatrixCase(BaseTestUtils):
	"""The users and records the permission matrix acts on."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser - test fixture
		cls.hash = frappe.generate_hash(length=6)
		# The guest rows assume the site shows published courses to guests.
		cls.addClassCleanup(cls._set_guest_access, cls._set_guest_access(1))
		cls._create_actors()
		cls._create_courses()
		cls._create_assessments()
		cls._create_batch_fixture()
		cls._create_learner_records()
		cls.targets = cls._targets()
		cls.scenarios = cls._scenarios()

	@staticmethod
	def _set_guest_access(value: int) -> int:
		previous = frappe.db.get_single_value("LMS Settings", "allow_guest_access")
		frappe.db.set_single_value("LMS Settings", "allow_guest_access", value)
		frappe.clear_document_cache("LMS Settings", "LMS Settings")
		return previous

	@classmethod
	def _create_actors(cls):
		roles = {
			"enrolled": "LMS Student",
			"outsider": "LMS Student",
			"instructor": "LMS Instructor",
			"other_creator": "LMS Instructor",
			"evaluator": "LMS Evaluator",
			"moderator": "Moderator",
		}
		cls.users = {"guest": "Guest"}
		for actor, role in roles.items():
			user = frappe.new_doc("User")
			user.update(
				{
					"email": f"pmu{frappe.generate_hash(length=10)}@example.com",
					"first_name": actor.title(),
					"user_type": "System User",
					"send_welcome_email": 0,
				}
			)
			user.append("roles", {"role": role})
			user.insert()
			# User.validate copies the name into `email`; a code path that confuses the two shows up here.
			email = f"pm-{actor.replace('_', '-')}-{cls.hash}@example.com"
			frappe.db.set_value("User", user.name, "email", email, update_modified=False)
			cls._require(
				frappe.db.get_value("User", user.name, "email") != user.name,
				"the matrix needs user IDs that are not emails",
			)
			# lms.lms.users.signup.add_lms_student_role gives every new user LMS Student.
			cls._require(
				set(frappe.get_roles(user.name)) - {"All", "Guest", "Desk User"} == {role, "LMS Student"},
				f"{actor} must hold exactly {role} and LMS Student",
			)
			cls.users[actor] = user.name

	@classmethod
	def _course(cls, label, **values):
		course = cls._create_course(f"PM {label} {cls.hash}", cls.users["instructor"])
		if values:
			frappe.db.set_value("LMS Course", course.name, values)
		return course.name

	@classmethod
	def _create_courses(cls):
		cls.course = cls._course("A")
		# Bookings need an evaluator with a schedule; not one of the actors.
		cls.course_evaluator = cls._create_user_with_other_email("PM Evaluator", ["LMS Evaluator"]).name
		cls._create_evaluator(cls.course_evaluator)
		cls._set_evaluator(cls.course, cls.course_evaluator)
		cls.other_evaluator = cls._create_user_with_other_email("PM Other Evaluator", ["LMS Evaluator"]).name
		cls._create_evaluator(cls.other_evaluator)
		cls.paid_course = cls._course("Paid", paid_course=1, course_price=100, currency="INR")
		cls.open_course = cls._course("Open")
		cls.draft_course = cls._course("Draft", published=0)
		frappe.set_user(cls.users["instructor"])  # nosemgrep: frappe-setuser - test fixture
		chapter = cls._create_chapter(f"PM Chapter {cls.hash}", cls.course)
		cls.chapter = chapter.name
		cls.lesson = cls._create_lesson(f"PM Lesson {cls.hash}", chapter.name, cls.course).name
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser - test fixture
		cls._create_chapter_reference(cls.course, cls.chapter)
		cls._create_lesson_reference(cls.chapter, cls.lesson)
		frappe.db.set_value(
			"Course Lesson",
			cls.lesson,
			{"instructor_content": INSTRUCTOR_ONLY, "instructor_notes": INSTRUCTOR_ONLY},
		)
		cls.preview_lesson = cls._outline(cls.course, "Preview", include_in_preview=1)[0]
		cls.draft_chapter, cls.draft_preview_lesson = cls._outline(
			cls.draft_course, "Draft", include_in_preview=1, with_chapter=True
		)
		cls.evaluated_course = cls._course("Evaluated", evaluation=1)
		cls.gated_course = cls._course("Gated", enforce_lesson_completion=1)
		cls.gate_open_lesson, cls.locked_lesson = cls._outline(cls.gated_course, "Gated", count=2)

	@classmethod
	def _outline(cls, course, label, count=1, with_chapter=False, **lesson_values) -> list[str]:
		"""A chapter of `count` lessons in order, filed in the course's outline."""
		chapter = cls._create_chapter(f"PM {label} Chapter {cls.hash}", course).name
		cls._create_chapter_reference(
			course, chapter, idx=frappe.db.count("Chapter Reference", {"parent": course}) + 1
		)
		lessons = []
		for idx in range(1, count + 1):
			lesson = cls._create_lesson(f"PM {label} Lesson {idx} {cls.hash}", chapter, course).name
			frappe.get_doc(
				{
					"doctype": "Lesson Reference",
					"lesson": lesson,
					"parent": chapter,
					"parenttype": "Course Chapter",
					"parentfield": "lessons",
					"idx": idx,
				}
			).insert()
			if lesson_values:
				frappe.db.set_value("Course Lesson", lesson, lesson_values)
			lessons.append(lesson)
		return [chapter, *lessons] if with_chapter else lessons

	@classmethod
	def _create_assessments(cls):
		cls.quiz = cls._create_quiz(cls._create_quiz_questions(), title=f"PM Quiz {cls.hash}").name
		cls.assignment = cls._create_assignment(f"PM Assignment {cls.hash}").name
		cls.second_assignment = cls._create_assignment(f"PM Assignment Two {cls.hash}").name
		cls.exercise = cls._create_programming_exercise(f"PM Exercise {cls.hash}").name
		for doctype, name in (
			("LMS Quiz", cls.quiz),
			("LMS Assignment", cls.assignment),
			("LMS Assignment", cls.second_assignment),
			("LMS Programming Exercise", cls.exercise),
		):
			cls._place_in_lesson(cls.course, doctype, name)

	@classmethod
	def _create_batch_fixture(cls):
		cls.batch = cls._make_batch("")
		# Closed to self-enrolment: restricted, or past its enrolment close date.
		cls.restricted_batch = cls._make_batch("Restricted", allow_self_enrollment=0)
		cls.closed_batch = cls._make_batch("Closed", allow_self_enrollment=1)
		frappe.db.set_value("LMS Batch", cls.closed_batch, "start_date", add_days(nowdate(), -1))

	@classmethod
	def _make_batch(cls, label, **values) -> str:
		batch = frappe.new_doc("LMS Batch")
		batch.update(
			{
				"title": f"PM {label + ' ' if label else ''}Batch {cls.hash}",
				"start_date": nowdate(),
				"end_date": add_days(nowdate(), 30),
				"start_time": "09:00:00",
				"end_time": "11:00:00",
				"timezone": "Asia/Kolkata",
				"published": 1,
				"description": "Matrix batch",
				"batch_details": "Matrix batch",
				"instructors": [{"instructor": cls.users["instructor"]}],
				"courses": [{"course": cls.course}],
				**values,
			}
		)
		return batch.insert().name

	@classmethod
	def _owned_by_learner(cls, doc):
		"""Owner-scoped DocPerms (if_owner) read `owner`, which an admin-made fixture would hold."""
		frappe.db.set_value(doc.doctype, doc.name, "owner", cls.users["enrolled"], update_modified=False)
		return doc.name

	@classmethod
	def _insert(cls, doctype, **values):
		return frappe.get_doc({"doctype": doctype, **values}).insert()

	@classmethod
	def _create_learner_records(cls):
		learner = cls.users["enrolled"]
		cls.enrollment = cls._create_enrollment(learner, cls.course).name
		cls._create_enrollment(learner, cls.gated_course)
		cls.batch_enrollment = cls._owned_by_learner(cls._create_batch_enrollment(learner, cls.batch))
		cls._create_batch_enrollment(learner, cls.restricted_batch)
		cls.feedback = cls._owned_by_learner(
			cls._insert(
				"LMS Batch Feedback",
				batch=cls.batch,
				member=learner,
				content=1,
				instructors=1,
				value=1,
				feedback="Matrix",
			)
		)
		cls._create_enrollment(learner, cls.evaluated_course)
		cls.review = cls._add_rating(cls.course, learner, 1, "Matrix").name
		frappe.db.set_value("LMS Batch", cls.batch, {"paid_batch": 1, "amount": 100, "currency": "INR"})
		# Paid for, or every later save of the row fails validate_payment.
		cls._payment(learner, "LMS Batch", cls.batch)
		cls.quiz_submission = cls._owned_by_learner(
			cls._insert(
				"LMS Quiz Submission",
				quiz=cls.quiz,
				member=learner,
				score=0,
				score_out_of=15,
				percentage=0,
				passing_percentage=70,
			)
		)
		cls.assignment_submission = cls._owned_by_learner(
			cls._insert("LMS Assignment Submission", assignment=cls.assignment, member=learner, answer="a")
		)
		run = frappe.new_doc("LMS Programming Exercise Submission", exercise=cls.exercise, member=learner)
		run.record_run(
			[{"input": "1", "output": "2", "expected_output": "3", "status": "Failed"}], "print(1)"
		)
		cls.exercise_submission = cls._owned_by_learner(run.insert())
		cls.progress = cls._owned_by_learner(
			cls._insert(
				"LMS Course Progress",
				course=cls.course,
				lesson=cls.lesson,
				member=learner,
				status="Partially Complete",
			)
		)
		cls._create_learner_paperwork(learner)

	@classmethod
	def _create_learner_paperwork(cls, learner):
		certificate = cls._create_certificate(cls.course, learner)
		frappe.db.set_value("LMS Certificate", certificate.name, "published", 0)
		cls.certificate, cls.template = certificate.name, certificate.template
		yesterday = add_days(nowdate(), -1)
		request = frappe.get_doc(
			{
				"doctype": "LMS Certificate Request",
				"course": cls.course,
				"member": learner,
				"evaluator": cls.course_evaluator,
				"date": yesterday,
				"start_time": "10:00:00",
				"end_time": "11:00:00",
			}
		)
		# A past booking, which the booking rules refuse to make.
		request.flags.ignore_validate = True
		request.insert()
		frappe.db.set_value("LMS Certificate Request", request.name, "status", "Completed")
		cls.certificate_request = cls._owned_by_learner(request)
		# Someone else's payment, for a learner to try to attach to their own enrolment.
		cls.payment = cls._payment(cls.users["moderator"], "LMS Course", cls.paid_course)

	@classmethod
	def _payment(cls, member, doctype, name):
		payment = frappe.get_doc(
			{
				"doctype": "LMS Payment",
				"member": member,
				"billing_name": "Matrix",
				"amount": 100,
				"currency": "INR",
				"payment_for_document_type": doctype,
				"payment_for_document": name,
				"payment_received": 1,
			}
		)
		return payment.insert(ignore_mandatory=True).name

	@classmethod
	def _targets(cls) -> dict[str | tuple[str, str], str]:
		"""The record each row acts on, by doctype, or by (doctype, action) for a variant."""
		variants = {
			("LMS Course", "published"): cls.course,
			("Course Chapter", "draft"): cls.draft_chapter,
			("Course Lesson", "preview"): cls.preview_lesson,
			("Course Lesson", "draft_preview"): cls.draft_preview_lesson,
			("Course Lesson", "gate_open"): cls.gate_open_lesson,
			("Course Lesson", "locked"): cls.locked_lesson,
		}
		return variants | {
			"LMS Quiz Submission": cls.quiz_submission,
			"LMS Assignment Submission": cls.assignment_submission,
			"LMS Programming Exercise Submission": cls.exercise_submission,
			"LMS Certificate": cls.certificate,
			"LMS Enrollment": cls.enrollment,
			"LMS Certificate Request": cls.certificate_request,
			"LMS Batch Enrollment": cls.batch_enrollment,
			"LMS Batch Feedback": cls.feedback,
			"LMS Course Progress": cls.progress,
			"LMS Course Review": cls.review,
			"LMS Course": cls.draft_course,
			"Course Chapter": cls.chapter,
			"Course Lesson": cls.lesson,
			"LMS Batch": cls.batch,
		}

	@classmethod
	def _scenarios(cls) -> dict[tuple[str, str], Scenario]:
		return cls._create_scenarios() | cls._write_scenarios()

	@classmethod
	def _create_scenarios(cls) -> dict[tuple[str, str], Scenario]:
		enrolled, outsider = cls.users["enrolled"], cls.users["outsider"]
		answer = {"assignment": cls.second_assignment, "answer": "mine"}
		exercise = {"exercise": cls.exercise, "code": "print(2)"}
		evaluation_date = add_days(nowdate(), 20)
		booking = {
			"course": cls.course,
			"date": evaluation_date,
			"day": getdate(evaluation_date).strftime("%A"),
			"start_time": "15:00:00",
			"end_time": "16:00:00",
		}
		certificate = {"course": cls.course, "batch_name": cls.batch, "template": cls.template}
		return {
			("LMS Quiz Submission", "create+score"): Scenario(
				{
					"quiz": cls.quiz,
					"member": SELF,
					"score": 15,
					"score_out_of": 15,
					"percentage": 100,
					"passing_percentage": 70,
				},
				("percentage",),
			),
			("LMS Assignment Submission", "create"): Scenario({**answer, "member": SELF}),
			("LMS Assignment Submission", "create+status"): Scenario(
				{**answer, "member": SELF, "status": "Pass"}, ("status",)
			),
			("LMS Assignment Submission", "create+for_enrolled"): Scenario({**answer, "member": enrolled}),
			("LMS Programming Exercise Submission", "create+status"): Scenario(
				{**exercise, "member": SELF, "status": "Passed"}, ("status",)
			),
			("LMS Programming Exercise Submission", "create+for_enrolled"): Scenario(
				{**exercise, "member": enrolled}
			),
			("LMS Certificate", "create+for_enrolled"): Scenario(
				{**certificate, "member": enrolled, "issue_date": nowdate()}
			),
			("LMS Certificate", "create+evaluated"): Scenario(
				{
					"course": cls.evaluated_course,
					"template": cls.template,
					"member": enrolled,
					"issue_date": nowdate(),
				}
			),
			("LMS Batch Feedback", "create+for_enrolled"): Scenario(
				{
					"batch": cls.restricted_batch,
					"member": enrolled,
					"content": 1,
					"instructors": 1,
					"value": 1,
					"feedback": "Filed by someone else",
				}
			),
			("LMS Enrollment", "create+paid_course"): Scenario({"course": cls.paid_course, "member": SELF}),
			("LMS Enrollment", "create"): Scenario({"course": cls.open_course, "member": SELF}),
			("LMS Enrollment", "create+purchased_certificate"): Scenario(
				{"course": cls.open_course, "member": SELF, "purchased_certificate": 1},
				("purchased_certificate",),
			),
			("LMS Enrollment", "create+payment"): Scenario(
				{"course": cls.open_course, "member": SELF, "payment": cls.payment}, ("payment",)
			),
			("LMS Enrollment", "create+for_outsider"): Scenario(
				{"course": cls.open_course, "member": outsider}
			),
			("LMS Certificate Request", "create"): Scenario({**booking, "member": SELF}),
			("LMS Certificate Request", "create+status"): Scenario(
				{**booking, "member": SELF, "status": "Completed"}, ("status",)
			),
			("LMS Certificate Request", "create+evaluator"): Scenario(
				{**booking, "member": SELF, "evaluator": cls.users["moderator"]}, ("evaluator",)
			),
			("LMS Certificate Request", "create+for_enrolled"): Scenario({**booking, "member": enrolled}),
			("LMS Certificate Request", "create+foreign_evaluator"): Scenario(
				{**booking, "member": enrolled, "evaluator": cls.other_evaluator}, ("evaluator",)
			),
			("LMS Batch Enrollment", "create+paid_batch"): Scenario({"batch": cls.batch, "member": SELF}),
			("LMS Batch Enrollment", "create+for_outsider"): Scenario(
				{"batch": cls.batch, "member": outsider}
			),
			("LMS Batch Enrollment", "create+restricted"): Scenario(
				{"batch": cls.restricted_batch, "member": SELF}
			),
			("LMS Batch Enrollment", "create+closed"): Scenario({"batch": cls.closed_batch, "member": SELF}),
			("LMS Batch Enrollment", "create+staff"): Scenario(
				{"batch": cls.batch, "member": SELF, "member_type": "Staff"}
			),
			("LMS Course Progress", "create"): Scenario(
				{"course": cls.course, "lesson": cls.second_lesson(), "member": SELF, "status": "Complete"}
			),
			("LMS Course Progress", "create+for_enrolled"): Scenario(
				{
					"course": cls.course,
					"lesson": cls.second_lesson(),
					"member": enrolled,
					"status": "Complete",
				}
			),
			("LMS Course", "create"): Scenario(
				{
					"title": UNIQUE,
					"short_introduction": "Matrix",
					"description": "Matrix",
					"instructors": [{"instructor": SELF}],
				}
			),
			("Course Lesson", "create"): Scenario({"chapter": cls.chapter, "title": UNIQUE}),
			("LMS Batch", "create"): Scenario(
				{
					"title": UNIQUE,
					"start_date": nowdate(),
					"end_date": add_days(nowdate(), 5),
					"start_time": "09:00:00",
					"end_time": "10:00:00",
					"timezone": "Asia/Kolkata",
					"description": "Matrix",
					"batch_details": "Matrix",
					"instructors": [{"instructor": SELF}],
				}
			),
		}

	@classmethod
	def second_lesson(cls) -> str:
		"""A lesson the learner has no progress on yet, so a create is not a duplicate."""
		if not getattr(cls, "_second_lesson", None):
			cls._second_lesson = cls._create_lesson(f"PM Lesson Two {cls.hash}", cls.chapter, cls.course).name
		return cls._second_lesson

	@classmethod
	def _write_scenarios(cls) -> dict[tuple[str, str], Scenario]:
		return {
			("LMS Quiz Submission", "write+score"): Scenario({"score": 15, "percentage": 100}),
			("LMS Assignment Submission", "write"): Scenario({"answer": "edited"}),
			("LMS Assignment Submission", "write+status"): Scenario({"status": "Pass"}),
			("LMS Programming Exercise Submission", "write+status"): Scenario({"status": "Passed"}),
			("LMS Programming Exercise Submission", "write+code"): Scenario({"code": "print(3)"}),
			("LMS Batch Feedback", "write"): Scenario({"feedback": "edited"}),
			("LMS Certificate", "write"): Scenario({"published": 1}),
			("LMS Enrollment", "write"): Scenario({"current_lesson": cls.lesson}),
			("LMS Enrollment", "write+score"): Scenario({"score": 100}),
			("LMS Enrollment", "write+passed_on"): Scenario({"passed_on": "2026-01-01 10:00:00"}),
			("LMS Enrollment", "write+started_on"): Scenario({"started_on": "2026-01-01 10:00:00"}),
			("LMS Enrollment", "write+acknowledged_on"): Scenario({"acknowledged_on": "2026-01-01 10:00:00"}),
			("LMS Enrollment", "write+signed_off_by"): Scenario({"signed_off_by": "Administrator"}),
			("LMS Enrollment", "write+purchased_certificate"): Scenario({"purchased_certificate": 1}),
			("LMS Enrollment", "write+progress"): Scenario({"progress": 100}),
			("LMS Enrollment", "write+payment"): Scenario({"payment": cls.payment}),
			("LMS Certificate Request", "write"): Scenario({"status": "Awaiting Result"}),
			("LMS Course Review", "write"): Scenario({"rating": 0.2}),
			("LMS Batch Enrollment", "write"): Scenario({"confirmation_email_sent": 1}),
			("LMS Course Progress", "write"): Scenario({"status": "Complete"}),
			("LMS Course", "write"): Scenario({"short_introduction": "edited"}),
			("Course Lesson", "write"): Scenario({"include_in_preview": 1}),
			("LMS Batch", "write"): Scenario({"description": "edited"}),
		}
