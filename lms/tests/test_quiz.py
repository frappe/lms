import base64
import json
import time

import frappe
import frappe.client
from frappe.utils import (
	add_days,
	add_to_date,
	convert_utc_to_system_timezone,
	get_datetime,
	now_datetime,
)

from lms.lms.doctype.lms_quiz.lms_quiz import get_quiz_with_questions, submit_quiz
from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import (
	check_answer,
	get_open_attempt,
	start_quiz_attempt,
)
from lms.lms.doctype.lms_quiz_submission.lms_quiz_submission import (
	MaximumAttemptsExceededError,
	can_grade_own_submission,
	grade_quiz_submission,
)
from lms.lms.quizzes.grading import answer_similarity, check_input_answers
from lms.lms.quizzes.proctoring import MAX_VIOLATION_EVENTS
from lms.lms.quizzes.questions import get_question_bank
from lms.lms.quizzes.violations import get_quiz_violation_logs
from lms.lms.roles import Role
from lms.lms.student_view import enroll_self, reset_course_progress
from lms.tests.test_helpers import BaseTestUtils, submit_quiz_attempt

RIGHT, WRONG = "Option 1", "Option 2"
ONE_PIXEL_PNG = base64.b64decode(
	"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M8AAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
)


def violations(count, severity="violation"):
	event = {"eventType": "tab_switch", "severity": severity, "timestamp": "2026-07-01T10:00:00Z"}
	return json.dumps([event] * count)


class QuizTestCase(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._user("Instructor", Role.INSTRUCTOR, Role.EVALUATOR)
		cls.other_instructor = cls._user("Other Instructor", Role.INSTRUCTOR, Role.EVALUATOR)
		cls.student = cls._user("Student")
		cls.outsider = cls._user("Outsider")
		cls.course = cls._course_with_lessons(cls.instructor).name
		cls._create_enrollment(cls.student, cls.course)
		cls.questions = [question.name for question in cls._create_quiz_questions()]
		frappe.db.set_value("LMS Question", cls.questions[0], "explanation_1", "Because.")
		cls.quiz = cls.new_quiz()

	@classmethod
	def new_quiz(cls, questions=None, **values):
		questions = questions or cls.questions
		quiz = cls._create_quiz(
			[frappe._dict(name=name) for name in questions], f"Quiz {frappe.generate_hash(length=6)}"
		)
		if values:
			quiz.update(values)
			quiz.save()
		cls._place_in_lesson(cls.course, "LMS Quiz", quiz.name)
		return quiz.name

	def answers(self, questions, answer=RIGHT):
		return json.dumps([{"question_name": question, "answer": [answer]} for question in questions])


class TestQuizReach(QuizTestCase):
	def test_only_learners_of_a_placing_course_take_the_quiz(self):
		frappe.set_user(self.outsider)
		for call in (
			lambda: get_quiz_with_questions(self.quiz),
			lambda: start_quiz_attempt(self.quiz),
			lambda: check_answer(self.quiz, self.questions[0], [RIGHT]),
		):
			with self.assertRaises(frappe.PermissionError):
				call()
		frappe.set_user(self.student)
		self.assertTrue(start_quiz_attempt(self.quiz)["questions"])

	def test_a_quiz_a_batch_runs_is_taken_only_by_that_batchs_students(self):
		suffix = frappe.generate_hash(length=6)
		questions = [frappe._dict(name=name) for name in self.questions]
		quiz = self._create_quiz(questions, f"Batch Quiz {suffix}").name
		batch = self._create_batch(self.course, self.instructor, f"Quiz Batch {suffix}", evaluator=None)
		batch.append("assessment", {"assessment_type": "LMS Quiz", "assessment_name": quiz})
		batch.save()
		batch_student = self._user("Batch Student")
		self._create_batch_enrollment(batch_student, batch.name)
		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			start_quiz_attempt(quiz)
		frappe.set_user(batch_student)
		self.assertTrue(start_quiz_attempt(quiz)["questions"])

	def test_a_learner_never_receives_the_answer_key(self):
		"""Ticket 73298, C-11: an explanation written on the right option names it."""
		frappe.set_user(self.student)
		self.assertEqual(get_quiz_with_questions(self.quiz)["questions_by_name"], {})
		row = start_quiz_attempt(self.quiz)["questions_by_name"][self.questions[0]]
		self.assertEqual([key for key in row if key.startswith(("explanation_", "is_correct_"))], [])

		frappe.set_user(self.instructor)
		staff_row = get_quiz_with_questions(self.quiz)["questions_by_name"][self.questions[0]]
		self.assertEqual(staff_row.get("explanation_1"), "Because.")

	def test_staff_enrolled_as_learners_get_no_answer_key_either(self):
		learner_staff = self._user("Enrolled Creator", Role.INSTRUCTOR)
		self._create_enrollment(learner_staff, self.course)
		frappe.set_user(learner_staff)
		self.assertEqual(get_quiz_with_questions(self.quiz)["questions_by_name"], {})

	def test_a_scheduled_quiz_is_closed_and_its_questions_hidden_before_it_opens(self):
		"""C-8."""
		quiz = self.new_quiz(enable_scheduling=1, schedule_start=add_days(now_datetime(), 2))
		frappe.set_user(self.student)
		with self.assertRaises(frappe.ValidationError):
			start_quiz_attempt(quiz)
		self.assertEqual(get_quiz_with_questions(quiz)["questions_by_name"], {})

	def test_a_closed_quiz_still_says_it_is_open_ended(self):
		question = frappe.get_doc(
			{"doctype": "LMS Question", "question": "Explain phishing", "type": "Open Ended"}
		).insert()
		quiz = self.new_quiz([question.name], enable_scheduling=1, schedule_start=add_days(now_datetime(), 2))
		frappe.set_user(self.student)
		payload = get_quiz_with_questions(quiz)
		self.assertEqual(payload["quiz"]["questions"], [])
		self.assertTrue(payload["quiz"]["is_open_ended"])

	def test_only_the_assessments_staff_read_the_question_bank(self):
		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			get_question_bank()
		frappe.set_user(self.other_instructor)
		self.assertFalse({row["name"] for row in get_question_bank()} & set(self.questions))


class TestQuizAndQuestionValidation(QuizTestCase):
	def test_a_quiz_needs_a_title(self):
		with self.assertRaises(frappe.MandatoryError):
			frappe.new_doc("LMS Quiz").insert()

	def test_a_question_needs_text(self):
		question = frappe.new_doc("LMS Question", question="<p></p>", type="Open Ended")
		with self.assertRaises(frappe.MandatoryError):
			question.insert()


class TestQuizAttempt(QuizTestCase):
	"""The attempt rules hold on the server: the browser held the clock, the draw and the key."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.limited = cls.new_quiz(show_answers=1, duration="10", shuffle_questions=1, limit_questions_to=2)

	def setUp(self):
		super().setUp()
		frappe.set_user(self.student)

	def submit(self, quiz, answers):
		return submit_quiz(quiz, answers)

	def test_a_submit_needs_a_started_attempt(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Start the quiz"):
			self.submit(self.quiz, self.answers(self.questions))

	def test_the_score_is_the_servers_sum_of_the_marks(self):
		start_quiz_attempt(self.quiz)
		results = json.loads(self.answers(self.questions[:2]))
		results.append({"question_name": self.questions[2], "answer": [WRONG], "marks": 5, "is_correct": 1})
		result = self.submit(self.quiz, json.dumps(results))
		submission = frappe.get_doc("LMS Quiz Submission", result["submission"])
		self.assertEqual((submission.score, submission.score_out_of), (10, 15))

	def test_the_pass_result_is_the_servers_whatever_the_browser_sends(self):
		start_quiz_attempt(self.quiz)
		forged = {"is_correct": 1, "marks": 5, "score": 15, "percentage": 100, "pass": True}
		results = [{"question_name": name, "answer": [WRONG], **forged} for name in self.questions]
		result = self.submit(self.quiz, json.dumps(results))
		self.assertEqual((result["score"], result["percentage"], result["pass"]), (0, 0, False))

	def test_a_question_whose_type_changed_is_scored_by_its_new_type(self):
		frappe.set_user("Administrator")
		question = self._create_quiz_questions()[0]
		quiz = self.new_quiz([question.name])
		question.update({"type": "User Input", "possibility_1": "forty two"})
		question.save()
		self.assertEqual(frappe.db.get_value("LMS Quiz Question", {"parent": quiz}, "type"), "User Input")
		frappe.db.set_value("LMS Quiz Question", {"parent": quiz}, "type", "Choices")
		frappe.set_user(self.student)
		start_quiz_attempt(quiz)
		self.assertEqual(self.submit(quiz, self.answers([question.name], "forty two"))["percentage"], 100)

	def test_a_question_removed_mid_attempt_does_not_block_the_submit(self):
		frappe.set_user("Administrator")
		quiz = self.new_quiz(show_answers=1)
		frappe.set_user(self.student)
		removed, kept = start_quiz_attempt(quiz)["questions"][:2]
		check_answer(quiz, removed, [RIGHT])
		frappe.set_user("Administrator")
		doc = frappe.get_doc("LMS Quiz", quiz)
		doc.questions = [row for row in doc.questions if row.question != removed]
		doc.save()
		frappe.set_user(self.student)
		resumed = start_quiz_attempt(quiz)
		self.assertTrue(resumed["resumed"])
		self.assertNotIn(removed, [*resumed["questions"], *resumed["checked"]])
		# A page opened before the change still sends the question.
		self.assertTrue(self.submit(quiz, self.answers([removed, kept]))["submission"])

	def test_the_first_checked_answer_counts(self):
		"""C-1: checking with no answer revealed the key, and submit scored whatever came next."""
		drawn = start_quiz_attempt(self.limited)["questions"]
		check_answer(self.limited, drawn[0], [])
		with self.assertRaisesRegex(frappe.ValidationError, "already checked"):
			check_answer(self.limited, drawn[0], [RIGHT])
		result = self.submit(self.limited, self.answers(drawn))
		self.assertEqual((result["correct"], result["score"]), (1, 5))

	def test_only_the_drawn_questions_are_scored(self):
		"""C-6: with a limit, the learner chose which questions counted."""
		drawn = start_quiz_attempt(self.limited)["questions"]
		left_out = next(question for question in self.questions if question not in drawn)
		with self.assertRaisesRegex(frappe.ValidationError, "questions of your attempt"):
			self.submit(self.limited, self.answers([left_out, drawn[0]]))
		again = start_quiz_attempt(self.limited)
		self.assertEqual(again["questions"], drawn)

	def test_after_the_time_limit_only_checked_answers_count(self):
		"""C-5: the time limit lived in the browser."""
		drawn = start_quiz_attempt(self.limited)["questions"]
		check_answer(self.limited, drawn[0], [RIGHT])
		deadline = add_to_date(now_datetime(), hours=-1)
		frappe.db.set_value("LMS Quiz Attempt", get_open_attempt(self.limited).name, "deadline", deadline)
		result = self.submit(self.limited, self.answers(drawn))
		reason = frappe.db.get_value("LMS Quiz Submission", result["submission"], "submission_reason")
		self.assertEqual((result["score"], reason), (5, "timer_expired"))

	def test_a_timed_attempt_ends_with_the_schedule_and_can_still_be_submitted(self):
		end = add_to_date(now_datetime(), minutes=5)
		frappe.set_user(self.instructor)
		quiz = self.new_quiz(
			duration=60, enable_scheduling=1, schedule_start=add_days(now_datetime(), -1), schedule_end=end
		)
		frappe.set_user(self.student)
		drawn = start_quiz_attempt(quiz)["questions"]
		attempt = get_open_attempt(quiz)
		self.assertEqual(get_datetime(attempt.deadline), get_datetime(end))
		frappe.db.set_value("LMS Quiz", quiz, "schedule_end", add_to_date(now_datetime(), hours=-1))
		frappe.db.set_value(
			"LMS Quiz Attempt", attempt.name, "deadline", add_to_date(now_datetime(), hours=-1)
		)
		result = self.submit(quiz, self.answers(drawn))
		reason = frappe.db.get_value("LMS Quiz Submission", result["submission"], "submission_reason")
		self.assertEqual(reason, "timer_expired")

	def test_resetting_student_view_closes_the_callers_open_attempt(self):
		frappe.set_user(self.instructor)
		quiz = self.new_quiz(show_answers=1)
		enroll_self("LMS Course", self.course)
		check_answer(quiz, start_quiz_attempt(quiz)["questions"][0], [RIGHT])
		reset_course_progress(self.course)
		self.assertEqual(start_quiz_attempt(quiz)["checked"], [])

	def test_attempts_stop_at_the_limit(self):
		frappe.db.set_value("LMS Quiz", self.quiz, "max_attempts", 1)
		submit_quiz_attempt(self.quiz, self.answers(self.questions))
		with self.assertRaises(MaximumAttemptsExceededError):
			start_quiz_attempt(self.quiz)

	def test_a_submission_holds_one_row_per_question_of_the_quiz(self):
		frappe.set_user("Administrator")
		stranger = self._create_quiz_questions()[0].name
		for questions in ([self.questions[0], self.questions[0]], [self.questions[0], stranger]):
			submission = frappe.new_doc("LMS Quiz Submission")
			submission.update(
				{"quiz": self.quiz, "member": self.student, "score_out_of": 15, "passing_percentage": 70}
			)
			for question in questions:
				submission.append(
					"result", {"question_name": question, "answer": RIGHT, "marks": 5, "marks_out_of": 5}
				)
			with self.subTest(questions=questions), self.assertRaises(frappe.ValidationError):
				submission.insert()

	def test_a_score_of_exactly_the_pass_mark_passes(self):
		submission = frappe.new_doc("LMS Quiz Submission", score=29, score_out_of=50)
		submission.set_percentage()
		self.assertEqual(submission.percentage, 58)

	def test_a_question_in_a_mixed_quiz_does_not_turn_open_ended(self):
		frappe.set_user("Administrator")
		question = frappe.get_doc("LMS Question", self.questions[0])
		question.type = "Open Ended"
		with self.assertRaises(frappe.ValidationError):
			question.save()

	def test_markup_in_an_answer_is_cleaned(self):
		question = frappe.get_doc({"doctype": "LMS Question", "question": "Explain", "type": "Open Ended"})
		frappe.set_user("Administrator")
		question.insert()
		quiz = self.new_quiz([question.name])
		frappe.set_user(self.student)
		answer = '<form action="https://evil.example"><input name="p"></form><b>mine</b><script>x()</script>'
		result = submit_quiz_attempt(quiz, json.dumps([{"question_name": question.name, "answer": [answer]}]))
		stored = frappe.get_doc("LMS Quiz Submission", result["submission"]).result[0].answer
		self.assertIn("<b>mine</b>", stored)
		for tag in ("<form", "<input", "<script"):
			self.assertNotIn(tag, stored)


class TestTypedAnswers(BaseTestUtils):
	def test_a_typed_answer_counts_when_it_is_close_enough(self):
		question = frappe.get_doc(
			doctype="LMS Question", question="Capital of France?", type="User Input", possibility_1="Paris"
		).insert()
		for answer, correct in (("paris", 1), ("Paris!", 1), ("Pariss", 1), ("", 0), ("London", 0)):
			with self.subTest(answer=answer):
				self.assertEqual(check_input_answers(question.name, answer), correct)

	def test_similarity_ignores_case_punctuation_and_word_order(self):
		for expected, answer, similarity in (
			("Sales Invoice", "invoice, SALES", 100),
			("Photosynthesis", "photosynthesys", 93),
			("Delivery Note", "Sales Order", 33),
			("नमस्ते", "गलत", 25),
		):
			with self.subTest(answer=answer):
				self.assertEqual(answer_similarity(expected, answer), similarity)


class TestOpenEndedGrading(QuizTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		question = frappe.get_doc(
			{"doctype": "LMS Question", "question": "Why?", "type": "Open Ended"}
		).insert()
		cls.open_question = question.name
		cls.open_quiz = cls.new_quiz([question.name], passing_percentage=50)

	def answer(self, member, **extra):
		frappe.set_user(member)
		row = {"question_name": self.open_question, "answer": ["Because."], **extra}
		result = submit_quiz_attempt(self.open_quiz, json.dumps([row]))
		frappe.set_user("Administrator")
		return result

	def grade(self, grader, submission, marks):
		row = frappe.db.get_value("LMS Quiz Result", {"parent": submission}, "name")
		frappe.set_user(grader)
		return grade_quiz_submission(submission, {row: marks})

	def test_marks_sent_by_the_learner_do_not_count(self):
		result = self.answer(self.student, marks=5, marks_out_of=5, is_correct=1)
		self.assertEqual(frappe.db.get_value("LMS Quiz Submission", result["submission"], "score"), 0)
		self.assertFalse(result["pass"])

	def test_an_answer_of_open_tags_is_read_once(self):
		started = time.monotonic()
		self.assertTrue(self.answer(self.student, answer=["<img" * 60_000])["submission"])
		self.assertLess(time.monotonic() - started, 3)

	def test_only_an_evaluator_of_the_course_grades_and_their_own_as_its_staff(self):
		"""C-2: only System Manager could grade."""
		submission = self.answer(self.student)["submission"]
		for grader in (self.other_instructor, self.student):
			with self.subTest(grader=grader), self.assertRaises(frappe.PermissionError):
				self.grade(grader, submission, 5)
		# A call that changes no mark must not hand the submission back either.
		frappe.set_user("Administrator")
		frappe.set_user(self._user("Bystander"))
		with self.assertRaises(frappe.PermissionError):
			grade_quiz_submission(submission, {})
		frappe.set_user(self.instructor)
		with self.assertRaises(frappe.ValidationError):
			grade_quiz_submission(submission, {})
		graded = self.grade(self.instructor, submission, 4)
		self.assertEqual((graded["score"], graded["percentage"]), (4, 80))
		self.assertEqual(graded["username"], frappe.db.get_value("User", self.student, "username"))

		frappe.set_user("Administrator")
		self._create_enrollment(self.instructor, self.course)
		own = self.answer(self.instructor)["submission"]
		self.assertEqual(self.grade(self.instructor, own, 5)["score"], 5)
		self.assertTrue(can_grade_own_submission(own))
		self.assertFalse(can_grade_own_submission(submission))
		own = self.answer(self.student)["submission"]
		with self.assertRaisesRegex(frappe.PermissionError, "your own submission"):
			self.grade(self.student, own, 5)

	def test_a_moderator_grades_through_a_generic_save_and_the_same_rules_apply(self):
		moderator = self._user("Moderator", Role.MODERATOR)
		submission = self.answer(self.student)["submission"]
		frappe.set_user(moderator)
		doc = frappe.get_doc("LMS Quiz Submission", submission)
		doc.result[0].marks = 3
		doc.save()
		self.assertEqual(frappe.db.get_value("LMS Quiz Submission", submission, "score"), 3)

		frappe.set_user(self.other_instructor)
		doc = frappe.get_doc("LMS Quiz Submission", submission)
		doc.result[0].marks = 4
		with self.assertRaises(frappe.PermissionError):
			# nosemgrep: lms-unjustified-ignore-permissions - the controller's own grader check must still refuse
			doc.save(ignore_permissions=True)

	def test_an_inline_answer_image_is_private_to_the_submission(self):
		encoded = base64.b64encode(ONE_PIXEL_PNG).decode()
		answer = f'<img src="data:image/png;filename=working-{frappe.generate_hash(length=6)}.png,{encoded}">'
		submission = self.answer(self.student, answer=[answer])["submission"]
		stored = frappe.get_doc("LMS Quiz Submission", submission).result[0].answer
		url = stored.split('src="', 1)[1].split('"', 1)[0].split("?", 1)[0]
		file = frappe.get_doc("File", {"file_url": url})
		self.assertTrue(url.startswith("/private/files/"))
		self.assertEqual(
			(file.attached_to_doctype, file.attached_to_name), ("LMS Quiz Submission", submission)
		)
		self.assertTrue(file.has_permission("read", user=self.student))
		self.assertFalse(file.has_permission("read", user=self.outsider))


class TestProctoring(QuizTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.proctored = cls.new_quiz(enable_proctoring=1, max_violations=3)

	def submit(self, **kwargs):
		frappe.set_user(self.student)
		result = submit_quiz_attempt(self.proctored, self.answers(self.questions), **kwargs)
		frappe.set_user("Administrator")
		return frappe.get_doc("LMS Quiz Submission", result["submission"])

	def test_the_violation_count_and_reason_follow_the_logged_events(self):
		for kwargs, count, reason in (
			({"violation_count": 0, "violation_events": violations(2)}, 2, "manual"),
			({"violation_count": 99, "violation_events": violations(1)}, 1, "manual"),
			({"violation_events": violations(2, "warning")}, 0, "manual"),
			({"submission_reason": "max_violations", "violation_events": violations(1)}, 1, "manual"),
			({"submission_reason": "manual", "violation_events": violations(3)}, 3, "max_violations"),
			({"submission_reason": "<script>alert(1)</script>"}, 0, "manual"),
		):
			with self.subTest(kwargs=kwargs):
				submission = self.submit(**kwargs)
				self.assertEqual((submission.violation_count, submission.submission_reason), (count, reason))

	def test_the_log_goes_with_its_submission(self):
		"""It used to block the author's Reset progress in student view."""
		submission = self.submit(violation_events=violations(1)).name
		frappe.delete_doc("LMS Quiz Submission", submission)
		self.assertFalse(frappe.db.exists("LMS Quiz Violation Log", {"quiz_submission": submission}))

	def test_the_log_reaches_the_quizs_staff_and_its_learner_only(self):
		submission = self.submit(violation_events=violations(1)).name
		for user in (self.instructor, self.student):
			frappe.set_user(user)
			with self.subTest(user=user):
				self.assertEqual(
					[log.event_type for log in get_quiz_violation_logs(submission)], ["tab_switch"]
				)
		log = frappe.db.get_value("LMS Quiz Violation Log", {"quiz_submission": submission})
		self.assertFalse(frappe.has_permission("LMS Quiz Violation Log", "read", log, user=self.student))
		for user in (self.other_instructor, self.outsider):
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				get_quiz_violation_logs(submission)

	def test_only_known_events_are_logged_and_a_flood_is_capped(self):
		known = {"event_type": "no_face", "severity": "made up"}
		junk = json.dumps(["tab_switch", 7, None, {"eventType": "keylogger", "severity": "violation"}, known])
		submission = self.submit(violation_events=junk)
		logs = frappe.get_all(
			"LMS Quiz Violation Log", {"quiz_submission": submission.name}, ["event_type", "severity"]
		)
		self.assertEqual([(log.event_type, log.severity) for log in logs], [("no_face", "violation")])
		self.assertEqual(submission.violation_count, 1)

		flood = self.submit(violation_events=violations(MAX_VIOLATION_EVENTS + 25))
		self.assertEqual(
			frappe.db.count("LMS Quiz Violation Log", {"quiz_submission": flood.name}), MAX_VIOLATION_EVENTS
		)
		self.assertEqual(flood.violation_count, MAX_VIOLATION_EVENTS)

		frappe.set_user(self.student)
		with self.assertRaises(frappe.ValidationError):
			submit_quiz_attempt(self.proctored, self.answers(self.questions), violation_events='{"a": 1}')

	def test_an_event_is_stamped_in_site_time_and_never_in_the_future(self):
		past = "2026-07-01T10:00:00Z"
		events = [
			{"eventType": "tab_switch", "timestamp": stamp}
			for stamp in (past, "2999-01-01T00:00:00Z", "soon")
		]
		submission = self.submit(violation_events=json.dumps(events)).name
		stamps = frappe.get_all(
			"LMS Quiz Violation Log", {"quiz_submission": submission}, pluck="timestamp", order_by="timestamp"
		)
		self.assertEqual(stamps[0], convert_utc_to_system_timezone(get_datetime(past)).replace(tzinfo=None))
		self.assertEqual(len(stamps), 3)
		for stamp in stamps[1:]:
			self.assertLessEqual(stamp, now_datetime())
			self.assertGreater(stamp, add_to_date(now_datetime(), minutes=-5))

	def test_nobody_writes_a_log_and_only_the_quizs_staff_list_it(self):
		submission = self.submit(violation_events=violations(1)).name
		log = {
			"doctype": "LMS Quiz Violation Log",
			"quiz_submission": submission,
			"event_type": "tab_switch",
			"severity": "warning",
		}
		for user in (self.student, self.outsider, self.instructor):
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				frappe.client.insert(log)
		filters = {"quiz_submission": submission}
		for user in (self.student, self.outsider):
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				frappe.client.get_list("LMS Quiz Violation Log", filters=filters)
		for user, count in ((self.other_instructor, 0), (self.instructor, 1)):
			frappe.set_user(user)
			with self.subTest(user=user):
				self.assertEqual(
					len(frappe.client.get_list("LMS Quiz Violation Log", filters=filters)), count
				)
