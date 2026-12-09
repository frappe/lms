# Copyright (c) 2026, FOSS United and contributors
# See license.txt
"""
Tests for quiz proctoring: violation event persistence and permission gates.

Organised into four layers:
  1. TestViolationEventNormalization  — pure unit tests on the client payload parser
  2. TestSaveViolationEventsDB        — integration: events actually land in DB
  3. TestSubmitQuizWithViolations     — integration: submit_quiz + violations end-to-end
  4. TestGetQuizViolationLogs         — permission checks + returned data shape
"""

import json
import unittest
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, convert_utc_to_system_timezone, get_datetime, now_datetime

from lms.lms.doctype.lms_quiz.lms_quiz import (
	MAX_VIOLATION_EVENTS,
	VIOLATION_EVENT_TYPES,
	_normalise_violation_events,
	_save_violation_events,
	get_quiz_violation_logs,
	submit_quiz,
)
from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import start_quiz_attempt
from lms.lms.test_helpers import BaseTestUtils, submit_quiz_attempt

# ---------------------------------------------------------------------------
# Shared fixture builders
# ---------------------------------------------------------------------------


def _normalise(*events):
	"""Client payload in, storable rows out."""
	return _normalise_violation_events(json.dumps(list(events)))


def _local(iso_utc):
	"""The site-timezone datetime a UTC stamp from the browser should be stored as."""
	return convert_utc_to_system_timezone(get_datetime(iso_utc)).replace(tzinfo=None)


def _make_question():
	q = frappe.new_doc("LMS Question")
	q.update(
		{
			"question": f"Proctoring test question {frappe.generate_hash(length=6)}?",
			"type": "Choices",
			"option_1": "Correct",
			"is_correct_1": 1,
			"option_2": "Wrong",
			"is_correct_2": 0,
		}
	)
	q.save(ignore_permissions=True)
	return q


def _make_quiz(question, title=None):
	title = title or f"Proctoring Quiz {frappe.generate_hash(length=6)}"
	quiz = frappe.new_doc("LMS Quiz")
	quiz.update(
		{
			"title": title,
			"passing_percentage": 50,
			"enable_proctoring": 1,
			"max_violations": 3,
		}
	)
	quiz.append("questions", {"question": question.name, "marks": 5})
	quiz.save(ignore_permissions=True)
	return quiz


def _make_user(email, roles, user_type="Website User"):
	if not frappe.db.exists("User", email):
		user = frappe.new_doc("User")
		user.update(
			{
				"email": email,
				"first_name": email.split("@")[0],
				"user_type": user_type,
				"send_welcome_email": 0,
			}
		)
		for role in roles:
			user.append("roles", {"role": role})
		user.insert(ignore_permissions=True)
	return email


def _make_submission(quiz_name, member="Administrator"):
	sub = frappe.new_doc("LMS Quiz Submission")
	sub.update(
		{
			"quiz": quiz_name,
			"member": member,
			"score": 0,
			"score_out_of": 5,
			"percentage": 0,
			"passing_percentage": 50,
		}
	)
	sub.save(ignore_permissions=True)
	return sub


def _get_logs(submission_name):
	return frappe.get_all(
		"LMS Quiz Violation Log",
		filters={"quiz_submission": submission_name},
		fields=["event_type", "severity", "timestamp"],
		order_by="timestamp asc",
		ignore_permissions=True,
	)


# ---------------------------------------------------------------------------
# 1. Pure unit tests — no DB writes
# ---------------------------------------------------------------------------


class TestViolationEventNormalization(unittest.TestCase):
	"""_normalise_violation_events decides what part of a learner-supplied payload is
	fit to store: known event types, known severities, timestamps that are neither
	unparseable nor in the future."""

	def test_iso_timestamps_are_converted_from_utc_to_site_timezone(self):
		# JS Date.toISOString() is always UTC; the stored value must be in the site's
		# timezone so it reads in the same clock as every other date on the page.
		cases = [
			("with_milliseconds", "2026-07-31T08:38:00.000Z"),
			("without_milliseconds", "2026-07-31T08:38:00Z"),
		]
		for case, timestamp in cases:
			with self.subTest(case=case):
				events = _normalise(
					{"eventType": "tab_switch", "severity": "violation", "timestamp": timestamp}
				)
				self.assertEqual(len(events), 1)
				self.assertEqual(events[0]["timestamp"], _local(timestamp))

	def test_timestamp_falls_back_to_server_now_when_unusable(self):
		cases = [
			("missing", {"eventType": "tab_switch", "severity": "violation"}),
			(
				"unparseable",
				{"eventType": "tab_switch", "severity": "violation", "timestamp": "not-a-date"},
			),
			(
				"in_the_future",
				{
					"eventType": "tab_switch",
					"severity": "violation",
					# A learner cannot backdate -- or postdate -- evidence by editing their clock.
					"timestamp": add_to_date(now_datetime(), years=1).isoformat(),
				},
			),
		]
		for case, event in cases:
			with self.subTest(case=case):
				events = _normalise(event)
				self.assertAlmostEqual(events[0]["timestamp"], now_datetime(), delta=timedelta(minutes=1))

	def test_event_type_is_read_from_either_case_with_camel_case_winning(self):
		cases = [
			(
				"camel_case_accepted",
				{"eventType": "no_face", "severity": "violation", "timestamp": "2026-01-01T00:00:00Z"},
				"no_face",
			),
			(
				"snake_case_accepted",
				{"event_type": "focus_loss", "severity": "violation", "timestamp": "2026-01-01T00:00:00Z"},
				"focus_loss",
			),
			(
				# If both keys exist, camelCase wins (matches JS payload shape).
				"camel_case_takes_precedence_over_snake_case",
				{"eventType": "tab_switch", "event_type": "no_face", "timestamp": "2026-01-01T00:00:00Z"},
				"tab_switch",
			),
		]
		for case, event, expected_type in cases:
			with self.subTest(case=case):
				events = _normalise(event)
				self.assertEqual(events[0]["event_type"], expected_type)

	def test_unknown_event_type_is_silently_dropped(self):
		events = _normalise(
			{"eventType": "hacked_event", "severity": "violation"},
			{"eventType": "tab_switch", "severity": "violation", "timestamp": "2026-01-01T00:00:00Z"},
		)
		self.assertEqual(len(events), 1)
		self.assertEqual(events[0]["event_type"], "tab_switch")

	def test_non_dict_entries_are_skipped(self):
		events = _normalise(
			"tab_switch",
			None,
			{"eventType": "tab_switch", "severity": "violation", "timestamp": "2026-01-01T00:00:00Z"},
		)
		self.assertEqual(len(events), 1)

	def test_unknown_severity_becomes_violation_and_warning_is_preserved(self):
		cases = [
			(
				"unknown_coerced_to_violation",
				{"eventType": "tab_switch", "severity": "critical", "timestamp": "2026-01-01T00:00:00Z"},
				"violation",
			),
			(
				"warning_preserved",
				{"eventType": "no_face", "severity": "warning", "timestamp": "2026-01-01T00:00:00Z"},
				"warning",
			),
		]
		for case, event, expected_severity in cases:
			with self.subTest(case=case):
				events = _normalise(event)
				self.assertEqual(events[0]["severity"], expected_severity)

	def test_empty_payload_yields_no_events(self):
		self.assertEqual(_normalise_violation_events(None), [])
		self.assertEqual(_normalise_violation_events(""), [])
		self.assertEqual(_normalise(), [])

	def test_event_list_is_capped(self):
		flood = [
			{"eventType": "tab_switch", "severity": "violation", "timestamp": "2026-01-01T00:00:00Z"}
		] * (MAX_VIOLATION_EVENTS + 50)
		self.assertEqual(len(_normalise(*flood)), MAX_VIOLATION_EVENTS)

	def test_payload_that_is_not_a_list_is_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			_normalise_violation_events(json.dumps({"eventType": "tab_switch"}))

	def test_every_valid_event_type_is_accepted(self):
		valid_types = [
			"tab_switch",
			"no_face",
			"multiple_faces",
			"focus_loss",
			"camera_disconnect",
			"fullscreen_exit",
		]
		events = _normalise(
			*[
				{"eventType": t, "severity": "violation", "timestamp": "2026-01-01T00:00:00Z"}
				for t in valid_types
			]
		)
		self.assertCountEqual([e["event_type"] for e in events], valid_types)


# ---------------------------------------------------------------------------
# 2. Integration — events actually written to the database
# ---------------------------------------------------------------------------


class TestSaveViolationEventsDB(IntegrationTestCase):
	"""_save_violation_events with a real DB submission."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.question = _make_question()
		cls.quiz = _make_quiz(cls.question)
		cls.submission = _make_submission(cls.quiz.name)

	def setUp(self):
		frappe.db.delete("LMS Quiz Violation Log", {"quiz_submission": self.submission.name})

	def test_the_log_lists_every_event_type_the_server_accepts(self):
		"""Rows are written without document validation, so a type missing from the options is
		stored, but the row cannot be saved again from Desk."""
		options = frappe.get_meta("LMS Quiz Violation Log").get_field("event_type").options.split("\n")
		self.assertCountEqual(options, VIOLATION_EVENT_TYPES)

	def test_timestamp_stored_in_site_timezone(self):
		_save_violation_events(
			self.submission.name,
			_normalise(
				{
					"eventType": "focus_loss",
					"severity": "violation",
					"timestamp": "2026-07-15T14:30:45.123Z",
				}
			),
		)
		logs = _get_logs(self.submission.name)
		self.assertEqual(get_datetime(logs[0].timestamp), _local("2026-07-15T14:30:45.123Z"))

	def test_empty_event_list_never_calls_bulk_insert(self):
		with patch("frappe.db.bulk_insert") as mock_insert:
			_save_violation_events("dummy-sub", [])
		mock_insert.assert_not_called()

	def test_multiple_calls_append_not_replace(self):
		_save_violation_events(
			self.submission.name,
			_normalise(
				{"eventType": "tab_switch", "severity": "violation", "timestamp": "2026-07-01T10:00:00Z"}
			),
		)
		_save_violation_events(
			self.submission.name,
			_normalise(
				{"eventType": "no_face", "severity": "violation", "timestamp": "2026-07-01T10:01:00Z"}
			),
		)
		logs = _get_logs(self.submission.name)
		self.assertEqual(len(logs), 2)


# ---------------------------------------------------------------------------
# 3. End-to-end: submit_quiz persists violation_count and violation_events
# ---------------------------------------------------------------------------


class TestSubmitQuizWithViolations(IntegrationTestCase):
	"""submit_quiz — violation_count, submission_reason, and violation_events are
	all persisted correctly through the full submission path."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.question = _make_question()
		cls.quiz = _make_quiz(cls.question)
		frappe.session.user = "Administrator"

	def _results(self):
		return json.dumps([{"question_name": self.question.name, "answer": ["Correct"]}])

	def _stored(self, submission, field):
		return frappe.db.get_value("LMS Quiz Submission", submission, field)

	def _violations(self, count):
		return json.dumps(
			[
				{"eventType": "tab_switch", "severity": "violation", "timestamp": "2026-07-01T10:00:00Z"}
				for _ in range(count)
			]
		)

	def test_violation_count_is_derived_from_the_events_not_the_reported_number(self):
		cases = [
			# No event list to derive from (the pagehide beacon), so the reported count stands.
			("reported_count_stands_with_no_events", dict(violation_count=2), 2, None),
			# A learner who logs two violations but reports none is recorded as two.
			(
				"reported_count_ignored_when_events_supplied",
				dict(violation_count=0, violation_events=self._violations(2)),
				2,
				None,
			),
			(
				"inflated_count_cut_back_to_the_events",
				dict(violation_count=99, violation_events=self._violations(1)),
				1,
				None,
			),
			(
				"warnings_do_not_count_as_violations",
				dict(
					violation_count=2,
					violation_events=json.dumps(
						[
							{
								"eventType": "tab_switch",
								"severity": "violation",
								"timestamp": "2026-07-01T10:00:00Z",
							},
							{
								"eventType": "no_face",
								"severity": "warning",
								"timestamp": "2026-07-01T10:01:00Z",
							},
						]
					),
				),
				1,
				2,
			),
		]
		for case, kwargs, expected_count, expected_log_rows in cases:
			with self.subTest(case=case):
				result = submit_quiz_attempt(self.quiz.name, results=self._results(), **kwargs)
				self.assertEqual(self._stored(result["submission"], "violation_count"), expected_count)
				if expected_log_rows is not None:
					self.assertEqual(len(_get_logs(result["submission"])), expected_log_rows)

	def test_submission_reason_must_be_backed_by_the_logged_violations(self):
		cases = [
			(
				# max_violations is 3 on the fixture quiz, so three logged violations back the claim.
				"saved_when_backed_by_enough_violations",
				dict(submission_reason="max_violations", violation_events=self._violations(3)),
				"max_violations",
			),
			(
				"unsupported_max_violations_claim_is_downgraded",
				dict(submission_reason="max_violations", violation_events=self._violations(1)),
				"manual",
			),
			(
				# Hiding an auto-submit behind "manual" does not work: the log outvotes the claim.
				"forced_to_max_violations_when_the_events_say_so",
				dict(submission_reason="manual", violation_events=self._violations(3)),
				"max_violations",
			),
			(
				"unknown_reason_falls_back_to_manual",
				dict(submission_reason="<script>alert(1)</script>"),
				"manual",
			),
		]
		for case, kwargs, expected_reason in cases:
			with self.subTest(case=case):
				result = submit_quiz_attempt(self.quiz.name, results=self._results(), **kwargs)
				self.assertEqual(self._stored(result["submission"], "submission_reason"), expected_reason)

	# Guards the result screen having only a score to show. Added on
	# quiz-share-link with its correct / wrong / not answered line.
	def test_it_counts_correct_wrong_and_unanswered(self):
		cases = [
			(["Correct"], {"correct": 1, "wrong": 0, "unanswered": 0}),
			(["Wrong"], {"correct": 0, "wrong": 1, "unanswered": 0}),
			([""], {"correct": 0, "wrong": 0, "unanswered": 1}),
		]
		for answer, expected in cases:
			with self.subTest(answer=answer):
				result = submit_quiz_attempt(
					self.quiz.name,
					results=json.dumps([{"question_name": self.question.name, "answer": answer}]),
				)
				counts = {key: result[key] for key in ("correct", "wrong", "unanswered")}
				self.assertEqual(counts, expected)

	# The result screen lists each question of the attempt with how it went.
	def test_it_lists_each_question_and_how_it_went(self):
		frappe.db.set_value("LMS Quiz", self.quiz.name, "show_answers", 1)
		frappe.db.set_value(
			"LMS Question", self.question.name, "question", "<p>Read it.</p><p>A &amp; B?</p>"
		)
		for answer, expected in ((["Correct"], True), (["Wrong"], False), ([""], None)):
			with self.subTest(answer=answer):
				result = submit_quiz_attempt(
					self.quiz.name,
					results=json.dumps([{"question_name": self.question.name, "answer": answer}]),
				)
				self.assertEqual(len(result["answers"]), 1)
				self.assertIs(result["answers"][0]["correct"], expected)
				self.assertTrue(result["answers"][0]["question"])
				self.assertEqual(result["answers"][0]["question"], "Read it. A & B?")

	# A quiz that hides answers does not say which questions were right either.
	def test_it_lists_no_questions_when_the_quiz_hides_answers(self):
		frappe.db.set_value("LMS Quiz", self.quiz.name, "show_answers", 0)
		result = submit_quiz_attempt(
			self.quiz.name,
			results=json.dumps([{"question_name": self.question.name, "answer": ["Wrong"]}]),
		)
		self.assertEqual(result["answers"], [])
		self.assertEqual(result["wrong"], 1)

	# Guards a quiz drawing part of its questions per attempt counting the rest
	# as unanswered. Added on quiz-share-link with the review of the counts.
	def test_unanswered_counts_only_the_questions_an_attempt_shows(self):
		extra = _make_question()
		quiz = _make_quiz(self.question)
		quiz.append("questions", {"question": extra.name, "marks": 5})
		quiz.shuffle_questions = 1
		quiz.limit_questions_to = 1
		quiz.save(ignore_permissions=True)
		try:
			drawn = start_quiz_attempt(quiz.name)["questions"]
			result = submit_quiz(
				quiz.name, results=json.dumps([{"question_name": drawn[0], "answer": ["Correct"]}])
			)
			self.assertEqual(result["unanswered"], 0)
		finally:
			frappe.db.delete("LMS Quiz Submission", {"quiz": quiz.name})
			frappe.db.delete("LMS Quiz", quiz.name)
			frappe.db.delete("LMS Question", extra.name)

	def test_events_are_ignored_when_proctoring_is_off(self):
		question = _make_question()
		quiz = _make_quiz(question)
		quiz.enable_proctoring = 0
		quiz.save(ignore_permissions=True)
		try:
			result = submit_quiz_attempt(
				quiz.name,
				results=json.dumps([{"question_name": question.name, "answer": ["Correct"]}]),
				violation_count=5,
				submission_reason="max_violations",
				violation_events=self._violations(5),
			)
			self.assertEqual(self._stored(result["submission"], "violation_count"), 0)
			self.assertEqual(self._stored(result["submission"], "submission_reason"), "manual")
			self.assertEqual(_get_logs(result["submission"]), [])
		finally:
			frappe.db.delete("LMS Quiz Submission", {"quiz": quiz.name})
			frappe.db.delete("LMS Quiz", quiz.name)
			frappe.db.delete("LMS Question", question.name)

	def test_submission_survives_a_failing_violation_log_write(self):
		# The frontend no longer retries on error, so a broken log write must not be
		# allowed to fail the submission it belongs to.
		with (
			patch("frappe.db.bulk_insert", side_effect=Exception("boom")),
			patch("frappe.log_error") as mock_log,
		):
			result = submit_quiz_attempt(
				self.quiz.name,
				results=self._results(),
				violation_count=1,
				violation_events=self._violations(1),
			)
		self.assertIn("submission", result)
		self.assertEqual(self._stored(result["submission"], "violation_count"), 1)
		# The audit-log write failed silently: the submission must not carry that
		# failure without a trace anywhere.
		mock_log.assert_called_once()

	def test_violation_events_persisted_when_provided(self):
		events = json.dumps(
			[
				{"eventType": "tab_switch", "severity": "violation", "timestamp": "2026-07-01T10:00:00Z"},
				{"eventType": "no_face", "severity": "warning", "timestamp": "2026-07-01T10:01:00Z"},
			]
		)
		result = submit_quiz_attempt(
			self.quiz.name,
			results=self._results(),
			violation_count=1,
			violation_events=events,
		)
		logs = _get_logs(result["submission"])
		self.assertEqual(len(logs), 2)
		saved_types = {log.event_type for log in logs}
		self.assertIn("tab_switch", saved_types)
		self.assertIn("no_face", saved_types)

	def test_invalid_violation_events_json_raises_validation_error(self):
		# _parse_json_arg rejects malformed JSON with a clean ValidationError rather
		# than a raw 500. Only a genuinely malformed payload gets this far — a payload
		# that parses is filtered down to what is storable instead of being rejected.
		with self.assertRaises(frappe.ValidationError):
			submit_quiz_attempt(
				self.quiz.name,
				results=self._results(),
				violation_events="not-valid-json",
			)

	def test_zero_violation_count_is_stored(self):
		result = submit_quiz_attempt(self.quiz.name, results=self._results(), violation_count=0)
		count = frappe.db.get_value("LMS Quiz Submission", result["submission"], "violation_count")
		self.assertEqual(count, 0)

	def test_invalid_event_types_in_payload_are_dropped_not_stored(self):
		events = json.dumps(
			[
				{"eventType": "illegal_action", "severity": "violation"},
				{"eventType": "tab_switch", "severity": "violation", "timestamp": "2026-07-01T10:00:00Z"},
			]
		)
		result = submit_quiz_attempt(
			self.quiz.name, results=self._results(), violation_count=1, violation_events=events
		)
		logs = _get_logs(result["submission"])
		self.assertEqual(len(logs), 1)
		self.assertEqual(logs[0].event_type, "tab_switch")


# ---------------------------------------------------------------------------
# 4. get_quiz_violation_logs — permission gates and data accuracy
# ---------------------------------------------------------------------------


# A 1x1 PNG, the smallest frame the server stores.
FRAME = (
	"data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
	"+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


class TestGetQuizViolationLogs(BaseTestUtils):
	"""Violation logs and their frames belong to the submission's reviewers."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.student = cls._create_user_with_other_email("Proctored", ["LMS Student"]).name
		cls.grader = cls._create_user_with_other_email("Grader", ["LMS Instructor"]).name
		cls.unrelated_creator = cls._create_user_with_other_email("Unrelated", ["LMS Instructor"]).name
		cls._require_no_moderators(cls.student, cls.grader, cls.unrelated_creator)

		cls.quiz = _make_quiz(_make_question())
		cls.quiz.append("authors", {"author": cls.grader})
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		cls.quiz.save(ignore_permissions=True)
		cls.submission = _make_submission(cls.quiz.name, member=cls.student)

		_save_violation_events(
			cls.submission.name,
			_normalise(
				{
					"eventType": "tab_switch",
					"severity": "violation",
					"timestamp": "2026-07-01T09:00:00Z",
					"frame": FRAME,
				},
				{"eventType": "no_face", "severity": "warning", "timestamp": "2026-07-01T09:01:00Z"},
			),
		)
		cls.log = frappe.db.get_value(
			"LMS Quiz Violation Log", {"quiz_submission": cls.submission.name, "event_type": "tab_switch"}
		)
		cls.frame = frappe.get_doc(
			"File", {"attached_to_doctype": "LMS Quiz Violation Log", "attached_to_name": cls.log}
		)

	def _call(self, user):
		frappe.set_user(user)
		return get_quiz_violation_logs(self.submission.name)

	def test_grader_reads_the_log_and_its_frame(self):
		logs = self._call(self.grader)
		self.assertEqual([log.event_type for log in logs], ["tab_switch", "no_face"])
		self.assertEqual(logs[0].frame, self.frame.file_url)
		self.assertTrue(frappe.has_permission("File", "read", doc=self.frame, user=self.grader))
		self.assertEqual(
			len(frappe.get_list("LMS Quiz Violation Log", {"quiz_submission": self.submission.name})), 2
		)

	def test_the_learner_reads_their_own_log_but_not_over_rest(self):
		"""The quiz summary shows the learner their own violations after submitting."""
		logs = self._call(self.student)
		self.assertEqual([log.event_type for log in logs], ["tab_switch", "no_face"])
		self.assertFalse(frappe.has_permission("LMS Quiz Violation Log", "read", self.log))

	def test_others_read_neither_the_log_nor_the_frame(self):
		other_learner = self._create_user_with_other_email("Other Proctored", ["LMS Student"]).name
		for user in (self.unrelated_creator, other_learner):
			with self.subTest(user=user):
				with self.assertRaises(frappe.PermissionError):
					self._call(user)
				frappe.set_user(user)
				self.assertFalse(frappe.has_permission("LMS Quiz Violation Log", "read", self.log))
		frappe.set_user(self.unrelated_creator)
		self.assertEqual(frappe.get_list("LMS Quiz Violation Log"), [])
		self.assertFalse(frappe.has_permission("File", "read", doc=self.frame))

	def test_nonexistent_submission_raises_validation_error(self):
		with self.assertRaises(frappe.ValidationError):
			get_quiz_violation_logs("nonexistent-submission-xyz")

	def test_each_event_keeps_its_own_severity_in_timestamp_order(self):
		logs = self._call("Administrator")
		self.assertEqual([log.severity for log in logs], ["violation", "warning"])
