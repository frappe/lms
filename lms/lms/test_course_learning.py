import json
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from lms.lms.ai import conversation, course_learning, course_plan, ideas, learner, situations
from lms.lms.ai.course_learning import plan_lessons
from lms.lms.test_course_plan import _plan
from lms.lms.test_helpers import BaseTestUtils


def _plan_with_scenario() -> dict:
	plan = _plan()
	plan["activities"].insert(
		1,
		{
			"activity_type": "Scenario",
			"title": "Smoke in the corridor",
			"summary": "Pick the safe way out.",
			"minutes": 2,
			"situation": "Smoke fills the corridor to the lift.",
			"choices": [
				{"text": "Take the lift", "correct": False, "explanation": "Lifts can stop in a fire."},
				{"text": "Take the far stairs", "correct": True, "explanation": "Stairs away from smoke."},
				{"text": "Wait at your desk", "correct": False, "explanation": "Leave at once."},
			],
		},
	)
	return plan


class TestCourseLearning(BaseTestUtils):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.course = course_plan.create(goal="Leave the building safely")
		self.course = course_plan.apply_plan(self.course, _plan_with_scenario())
		frappe.db.set_value("LMS Course", self.course, {"published": 1, "passing_score": 80})
		self.lessons = {row["kind"]: row["name"] for row in plan_lessons(self.course)}
		self.learner = self._create_user(
			"course.learner@example.com", "Course", "Learner", roles=["LMS Student"]
		)
		self.enrollment = self._create_enrollment(self.learner.name, self.course).name
		self.addCleanup(self._remove)

	def _remove(self):
		frappe.set_user("Administrator")
		frappe.db.delete("LMS Lesson Evidence", {"course": self.course})
		frappe.db.delete("LMS Course Progress", {"course": self.course})
		frappe.db.delete("LMS Quiz Submission", {"course": self.course})
		frappe.delete_doc("LMS Enrollment", self.enrollment, force=True)
		course_plan.clear_outline(self.course)
		frappe.delete_doc("LMS Course", self.course, force=True)

	def _as_learner(self):
		frappe.set_user(self.learner.name)

	def _lumi_evidence(self) -> str:
		"""What start_teaching files, without opening a Flow session."""
		enrollment = frappe.get_doc("LMS Enrollment", self.enrollment)
		return course_learning._save_evidence(
			enrollment, self.lessons["lumi"], "lumi", status="Recorded", passed=0
		).name

	def _completed(self, lesson: str) -> bool:
		return bool(
			frappe.db.exists(
				"LMS Course Progress", {"lesson": lesson, "member": self.learner.name, "status": "Complete"}
			)
		)

	def test_the_learner_sees_a_scenario_without_its_answer(self):
		self._as_learner()
		state = course_learning.lesson_state(self.lessons["scenario"])
		self.assertEqual(state["kind"], "scenario")
		self.assertNotIn("correct", state["content"]["choices"][0])
		self.assertFalse(state["done"])

	def test_answering_a_scenario_completes_its_lesson(self):
		self._as_learner()
		result = course_learning.submit_scenario(self.lessons["scenario"], 1)
		self.assertEqual(result["score"], 100)
		self.assertTrue(self._completed(self.lessons["scenario"]))
		self.assertEqual(frappe.db.get_value("LMS Enrollment", self.enrollment, "score"), 100)

	def test_a_lesson_with_lumi_waits_for_lumi(self):
		from lms.lms.doctype.course_lesson.course_lesson import save_progress

		self._as_learner()
		save_progress(self.lessons["lumi"], self.course)
		self.assertFalse(self._completed(self.lessons["lumi"]))

		evidence = self._lumi_evidence()
		self.assertEqual(ideas.confirm(evidence, 0, needed_teaching=True), [])
		self.assertEqual(ideas.unconfirmed(evidence), [])
		course_learning.finish_teaching(evidence, "Knew one way out; taught the second.")
		self.assertTrue(self._completed(self.lessons["lumi"]))

	# Guards a page loaded again by mistake: the lesson went back to its start screen, and the
	# learner began again with every key idea unticked.
	def test_an_unfinished_lesson_left_a_short_while_ago_opens_where_it_was(self):
		self._as_learner()
		evidence = frappe.get_doc("LMS Lesson Evidence", self._lumi_evidence())
		evidence.flow_session = "flow-resume-session"
		used = {"now": now_datetime()}

		def last_used(doctype, filters, fieldname=None, *args, **kwargs):
			if doctype == "Flow Session":
				mine = filters == {"name": "flow-resume-session", "owner": self.learner.name}
				return used["now"] if mine else None
			return real(doctype, filters, fieldname, *args, **kwargs)

		real = frappe.db.get_value
		with patch.object(frappe.db, "get_value", side_effect=last_used):
			resume = course_learning._conversation_to_resume
			self.assertEqual(resume(evidence, self.learner.name), "flow-resume-session")
			# Someone else's conversation is never opened, nor one that went cold a day ago.
			self.assertIsNone(resume(evidence, "someone.else@example.com"))
			used["now"] = add_to_date(now_datetime(), hours=-25)
			self.assertIsNone(resume(evidence, self.learner.name))
			# A finished lesson with every idea confirmed opens on its own screen, and a lesson
			# never started has nothing. One gone through again, ideas still to confirm, opens.
			used["now"] = now_datetime()
			evidence.status = "Graded"
			self.assertEqual(resume(evidence, self.learner.name), "flow-resume-session")
			for idea in range(len(ideas.unconfirmed(evidence.name))):
				ideas.confirm(evidence.name, idea, needed_teaching=False)
			self.assertIsNone(resume(evidence, self.learner.name))
			self.assertIsNone(resume(None, self.learner.name))

	# Guards the same questions about their job at the start of every course: what a learner
	# said about their work is kept for a week, and the next course's brief carries it.
	def test_what_they_said_about_their_work_reaches_their_next_course(self):
		from lms.lms.ai import about_learner

		self._as_learner()
		self.assertIsNone(about_learner.recall(self.learner.name))
		about_learner.remember(self.enrollment, "Builds   the product and runs team calls most days.")
		said = "Builds the product and runs team calls most days."
		self.assertEqual(about_learner.recall(self.learner.name), said)
		self.assertIsNone(about_learner.recall("someone.else@example.com"))

		# Another course of theirs: its brief has it, and using it there keeps it a week more.
		frappe.set_user("Administrator")
		other = course_plan.create(goal="Handle a data request")
		other = course_plan.apply_plan(other, _plan_with_scenario())
		frappe.db.set_value("LMS Course", other, "published", 1)
		second = self._create_enrollment(self.learner.name, other).name
		self._as_learner()
		lesson = next(row["name"] for row in plan_lessons(other) if row["kind"] == "lumi")
		with patch.object(conversation, "_idea_passages", return_value={}):
			brief = course_learning._tutor_brief(frappe.get_doc("LMS Enrollment", second), lesson)
		self.assertEqual(json.loads(brief.split("\n", 1)[1])["what_they_told_you_about_their_work"], said)
		about_learner.remember(second, None)
		self.assertEqual(frappe.db.get_value("LMS Enrollment", second, "learner_about"), said)

		# A week after they last learned, it is gone, and the brief no longer names it.
		old = add_to_date(now_datetime(), days=-8)
		frappe.db.set_value("LMS Enrollment", {"member": self.learner.name}, "learner_about_on", old)
		self.assertIsNone(about_learner.recall(self.learner.name))
		with patch.object(conversation, "_idea_passages", return_value={}):
			brief = course_learning._tutor_brief(frappe.get_doc("LMS Enrollment", second), lesson)
		self.assertNotIn("what_they_told_you_about_their_work", brief)

	# Guards Reset progress in Student view: the lesson with Lumi kept its record, so a lesson
	# just reset still had its key ideas and would open its old conversation again.
	def test_a_learner_can_read_each_key_ideas_notes_and_source(self):
		self._as_learner()
		state = course_learning.lesson_state(self.lessons["lumi"])
		self.assertEqual(state["ideas"][0]["body"], "Every floor has two.")
		self.assertEqual(state["ideas"][0]["source"], "")

	def test_student_views_reset_clears_the_lesson_with_lumi(self):
		from lms.lms import student_view

		self._as_learner()
		evidence = self._lumi_evidence()
		ideas.confirm(evidence, 0, needed_teaching=False)
		student_view.reset_course_progress(self.course)
		self.assertFalse(frappe.db.exists("LMS Lesson Evidence", evidence))
		state = course_learning.lesson_state(self.lessons["lumi"])
		self.assertIsNone(state["resume_session"])
		self.assertFalse(any(idea["confirmed"] for idea in state["ideas"]))

	# Guards a lesson gone through again: the key ideas stayed ticked and Lumi was told straight
	# away that every idea was done. Now it is a fresh run, and the lesson and the pass stand.
	def test_a_finished_lesson_gone_through_again_is_a_fresh_run_that_keeps_the_pass(self):
		from lms.lms.ai import about_learner

		self._as_learner()
		evidence = self._lumi_evidence()
		ideas.record_moment(evidence, 0, False)
		for idea in range(len(ideas.unconfirmed(evidence))):
			ideas.confirm(evidence, idea, needed_teaching=False)
		course_learning.finish_teaching(evidence, "Knew it all.")
		self.assertTrue(self._completed(self.lessons["lumi"]))
		situations.remember(evidence, "Saw a fire door propped open.")
		about_learner.remember(self.enrollment, "Runs the warehouse night shift.")
		passed_on = frappe.db.get_value("LMS Enrollment", self.enrollment, "passed_on")
		progress = frappe.db.get_value("LMS Enrollment", self.enrollment, "progress")

		frappe.db.sql(
			"insert into `tabFlow Session` (name, owner, modified) values (%s, %s, %s)",
			("again-session", self.learner.name, now_datetime()),
		)
		with (
			# Takes the session as Start does, building the brief it would compare against.
			patch.object(
				course_learning.openings, "take", side_effect=lambda *args: (args[-1](), "again-session")[1]
			),
			patch.object(course_learning, "_tutor_brief", return_value="BRIEF") as briefed,
		):
			self.assertEqual(course_learning.start_teaching(self.lessons["lumi"]), "again-session")
		self.assertTrue(briefed.call_args.kwargs["taken_before"])

		# A fresh run: every key idea to confirm again, and the earlier misses gone.
		record = frappe.get_doc("LMS Lesson Evidence", evidence)
		self.assertEqual(
			len(ideas.unconfirmed(evidence)), len(learner.lesson_key_ideas(self.lessons["lumi"], self.course))
		)
		self.assertEqual(ideas.progress(record), {})
		# The lesson, the course's progress and its pass all stand.
		self.assertEqual((record.status, record.passed, record.flow_session), ("Graded", 1, "again-session"))
		self.assertTrue(self._completed(self.lessons["lumi"]))
		self.assertEqual(frappe.db.get_value("LMS Enrollment", self.enrollment, "progress"), progress)
		self.assertEqual(frappe.db.get_value("LMS Enrollment", self.enrollment, "passed_on"), passed_on)
		# What they told Lumi stays, and a reload opens the run again.
		enrollment = frappe.get_doc("LMS Enrollment", self.enrollment)
		self.assertEqual(situations.recall(enrollment), ["Saw a fire door propped open."])
		self.assertEqual(about_learner.recall(self.learner.name), "Runs the warehouse night shift.")
		self.assertEqual(course_learning._conversation_to_resume(record, self.learner.name), "again-session")
		# The Finish page and the progress dialog still count every idea as understood.
		row = next(
			r for r in course_learning.learner_summary(self.enrollment)["lessons"] if r["kind"] == "lumi"
		)
		self.assertEqual((row["confirmed"], row["done"]), (row["total"], True))
		# The lesson's own screen shows the run while it is open, and every idea once it is not.
		state = course_learning.lesson_state(self.lessons["lumi"])
		self.assertFalse(any(idea["confirmed"] for idea in state["ideas"]))
		two_days_ago = add_to_date(now_datetime(), days=-2)
		frappe.db.set_value("Flow Session", "again-session", "modified", two_days_ago, update_modified=False)
		state = course_learning.lesson_state(self.lessons["lumi"])
		self.assertIsNone(state["resume_session"])
		self.assertTrue(all(idea["confirmed"] for idea in state["ideas"]))
		# Once its last idea is confirmed, it is done and opens on the finished screen again.
		for idea in range(len(ideas.unconfirmed(evidence))):
			ideas.confirm(evidence, idea, needed_teaching=False)
		record.reload()
		self.assertIsNone(course_learning._conversation_to_resume(record, self.learner.name))

	# Guards the promise on the lesson page: what a learner tells Lumi, their role and the
	# situations they describe, goes seven days after their last lesson, from storage too.
	def test_what_they_told_lumi_goes_a_week_after_their_last_lesson(self):
		from lms.lms.ai import about_learner

		self._as_learner()
		evidence = self._lumi_evidence()
		situations.remember(evidence, "Saw a fire door propped open.")
		about_learner.remember(self.enrollment, "Runs the warehouse night shift.")

		def enrollment():
			return frappe.get_doc("LMS Enrollment", self.enrollment)

		self.assertEqual(situations.recall(enrollment()), ["Saw a fire door propped open."])

		# Eight days without a lesson: Lumi no longer sees it, and the daily job deletes it.
		old = add_to_date(now_datetime(), days=-8)
		frappe.db.set_value(
			"LMS Enrollment",
			self.enrollment,
			{"learner_situations_on": old, "learner_about_on": old},
			update_modified=False,
		)
		self.assertEqual(situations.recall(enrollment()), [])
		self.assertIsNone(about_learner.recall(self.learner.name))
		about_learner.forget_expired()
		self.assertFalse(enrollment().learner_situations)
		self.assertFalse(enrollment().learner_about)

	def test_a_new_lesson_keeps_what_they_said_for_another_week(self):
		self._as_learner()
		evidence = self._lumi_evidence()
		situations.remember(evidence, "Saw a fire door propped open.")
		six_days_ago = add_to_date(now_datetime(), days=-6)
		frappe.db.set_value(
			"LMS Enrollment", self.enrollment, "learner_situations_on", six_days_ago, update_modified=False
		)
		course_learning._renew_memory(self.enrollment)
		kept_on = frappe.db.get_value("LMS Enrollment", self.enrollment, "learner_situations_on")
		self.assertGreater(kept_on, add_to_date(now_datetime(), minutes=-1))

	def test_starting_a_course_over_forgets_what_they_said_about_their_work(self):
		from lms.lms.ai import about_learner

		about_learner.remember(self.enrollment, "Runs the warehouse night shift.")
		frappe.set_user("Administrator")
		course_learning.reset(self.enrollment)
		self.assertIsNone(about_learner.recall(self.learner.name))

	def test_the_course_pass_mark_decides_a_role_play(self):
		self._as_learner()
		enrollment = frappe.get_doc("LMS Enrollment", self.enrollment)
		evidence = course_learning._save_evidence(
			enrollment, self.lessons["roleplay"], "roleplay", status="Grading", passed=0
		)
		frappe.set_user("Administrator")
		course_learning.record_grade(evidence.name, 65, [], "Calm, but name the stairs.")
		self.assertFalse(frappe.db.get_value("LMS Lesson Evidence", evidence.name, "passed"))
		self.assertTrue(self._completed(self.lessons["roleplay"]))

	def test_the_course_is_passed_once_every_lesson_and_the_score_are_there(self):
		self._as_learner()
		course_learning.submit_scenario(self.lessons["scenario"], 1)
		course_learning.finish_teaching(self._lumi_evidence(), "Done.")
		enrollment = frappe.get_doc("LMS Enrollment", self.enrollment)
		roleplay = course_learning._save_evidence(
			enrollment, self.lessons["roleplay"], "roleplay", status="Grading", passed=0
		)
		frappe.set_user("Administrator")
		course_learning.record_grade(roleplay.name, 90, [], "Clear.")
		self._as_learner()
		self.assertFalse(frappe.db.get_value("LMS Enrollment", self.enrollment, "passed_on"))

		quiz = learner.ai_block(self.lessons["quiz"], "quiz")["quiz"]
		frappe.set_user("Administrator")
		submission = frappe.get_doc(
			{
				"doctype": "LMS Quiz Submission",
				"quiz": quiz,
				"course": self.course,
				"member": self.learner.name,
				"passing_percentage": 80,
			}
		).insert()
		# The controller scores the answers; this stands in for a fully right attempt.
		frappe.db.set_value("LMS Quiz Submission", submission.name, {"score": 2, "percentage": 100})
		from lms.lms.doctype.course_lesson.course_lesson import save_progress

		self._as_learner()
		save_progress(self.lessons["quiz"], self.course)

		state = course_learning.refresh_enrollment(self.enrollment)
		self.assertEqual(state["status"], "Passed", state)
		self.assertTrue(frappe.db.get_value("LMS Enrollment", self.enrollment, "passed_on"))

	def test_a_learner_cannot_write_their_own_result(self):
		self._as_learner()
		enrollment = frappe.get_doc("LMS Enrollment", self.enrollment)
		enrollment.update({"score": 100, "signed_off_by": "Administrator", "passed_on": frappe.utils.now()})
		enrollment.save()
		saved = frappe.db.get_value(
			"LMS Enrollment", self.enrollment, ["score", "signed_off_by", "passed_on"], as_dict=True
		)
		self.assertFalse(saved.score)
		self.assertFalse(saved.signed_off_by)
		self.assertFalse(saved.passed_on)

	def test_the_tutor_finds_a_course_lesson_by_its_session(self):
		evidence = self._lumi_evidence()
		frappe.db.set_value("LMS Lesson Evidence", evidence, "flow_session", "flow-test-session")
		found = learner.for_session("flow-test-session", self.learner.name, kind="lumi")
		self.assertEqual(found.evidence, evidence)
		self.assertEqual(found.course, self.course)
		self.assertEqual(found.key_ideas[0]["heading"], "Know two ways out")
		self.assertIsNone(learner.for_session("flow-test-session", self.learner.name, kind="roleplay"))
		self.assertEqual(
			json.loads(frappe.db.get_value("LMS Lesson Evidence", evidence, "idea_state") or "{}"), {}
		)

	def test_the_summary_shows_each_part_and_what_is_left(self):
		self._as_learner()
		course_learning.submit_scenario(self.lessons["scenario"], 0)
		summary = course_learning.learner_summary(self.enrollment)

		kinds = [row["kind"] for row in summary["lessons"]]
		self.assertEqual(kinds, ["lumi", "scenario", "roleplay", "quiz"])
		self.assertEqual(summary["done"], 1)
		self.assertEqual(summary["total"], 4)
		scenario = summary["lessons"][1]
		self.assertTrue(scenario["done"])
		self.assertEqual(scenario["score"], 0)
		self.assertEqual(summary["lessons"][0]["detail"], "0 of 1 key ideas")
		self.assertEqual(summary["status"], "In Progress")

	def test_a_role_play_partner_an_older_plan_left_nameless_gets_its_name(self):
		lesson = self.lessons["roleplay"]
		content = json.loads(frappe.db.get_value("Course Lesson", lesson, "content"))
		content["blocks"][0]["data"] = {"cast": "brannoc", "character_role": "Visitor", "rubric": []}
		frappe.db.set_value("Course Lesson", lesson, "content", json.dumps(content))
		self.assertEqual(learner.ai_block(lesson, "roleplay")["character"], "Brannoc")

	def test_what_the_learner_tells_lumi_stays_with_their_enrollment(self):
		evidence = self._lumi_evidence()
		situations.remember(evidence, "  A visitor shouted at me   at the front desk. ")
		situations.remember(evidence, "a visitor shouted at me at the front desk.")
		for n in range(situations.MAX_SITUATIONS):
			situations.remember(evidence, f"Situation {n}")

		kept = situations.recall(frappe.get_doc("LMS Enrollment", self.enrollment))
		self.assertEqual(len(kept), situations.MAX_SITUATIONS)
		self.assertEqual(kept[-1], f"Situation {situations.MAX_SITUATIONS - 1}")
		self.assertNotIn("A visitor shouted at me at the front desk.", kept)

	# Guards one story kept again and again in new words, which Lumi then kept bringing up.
	def test_a_situation_told_again_in_other_words_is_kept_once(self):
		evidence = self._lumi_evidence()
		situations.remember(evidence, "A colleague stared at me in the weekly meetings with the apps team.")
		situations.remember(
			evidence, "A colleague has stared at me, including in weekly meetings with the apps team."
		)
		situations.remember(evidence, "A client shouted at me on a video call.")

		kept = situations.recall(frappe.get_doc("LMS Enrollment", self.enrollment))
		self.assertEqual(len(kept), 2)

	def test_two_stories_that_differ_in_one_word_are_both_kept(self):
		evidence = self._lumi_evidence()
		situations.remember(evidence, "My manager rejected my leave request.")
		situations.remember(evidence, "My manager approved my leave request.")
		kept = situations.recall(frappe.get_doc("LMS Enrollment", self.enrollment))
		self.assertEqual(len(kept), 2)

	# Guards "I got no raise" dropped as a retelling of "I got a raise".
	def test_a_story_and_its_opposite_are_both_kept(self):
		evidence = self._lumi_evidence()
		situations.remember(evidence, "I got a raise this year.")
		situations.remember(evidence, "I got no raise this year.")
		situations.remember(evidence, "My manager approved my leave request for the holidays.")
		situations.remember(evidence, "My manager never approved my leave request for the holidays.")
		kept = situations.recall(frappe.get_doc("LMS Enrollment", self.enrollment))
		self.assertEqual(len(kept), 4)

	def test_a_story_in_another_script_told_twice_is_kept_once(self):
		evidence = self._lumi_evidence()
		situations.remember(evidence, "एक सहकर्मी मीटिंग में घूरता है।")
		situations.remember(evidence, "एक सहकर्मी मीटिंग में घूरता है।")
		kept = situations.recall(frappe.get_doc("LMS Enrollment", self.enrollment))
		self.assertEqual(len(kept), 1)

	def test_two_different_stories_in_another_script_are_both_kept(self):
		evidence = self._lumi_evidence()
		situations.remember(evidence, "मेरे सहकर्मी ने मेरे कपड़ों पर टिप्पणी की।")
		situations.remember(evidence, "मेरे सहकर्मी ने मेरी शक्ल पर टिप्पणी की।")
		kept = situations.recall(frappe.get_doc("LMS Enrollment", self.enrollment))
		self.assertEqual(len(kept), 2)

	def test_two_stories_in_another_script_that_share_an_english_word_are_both_kept(self):
		evidence = self._lumi_evidence()
		situations.remember(evidence, "मैंने IC को शिकायत भेजी।")
		situations.remember(evidence, "मेरे मैनेजर ने IC की बैठक रद्द कर दी।")
		kept = situations.recall(frappe.get_doc("LMS Enrollment", self.enrollment))
		self.assertEqual(len(kept), 2)

	def test_the_role_play_brief_carries_their_situations(self):
		brief = conversation.roleplay_brief(
			{"cast": "odalie", "character": "Odalie"}, ["My desk faces the door."]
		)
		self.assertEqual(
			json.loads(brief[len("BRIEF\n") :])["the_learners_own_situations"], ["My desk faces the door."]
		)

	def test_recall_survives_bad_data(self):
		self.assertEqual(situations.recall(frappe._dict(learner_situations="not json")), [])

	def test_a_lesson_with_lumi_keeps_the_streak_before_it_is_complete(self):
		from lms.lms.api import fetch_activity_dates

		self._lumi_evidence()
		today = frappe.utils.getdate()
		self.assertIn(today, [frappe.utils.getdate(d) for d in fetch_activity_dates(self.learner.name)])

	def test_the_authors_student_view_is_not_learning(self):
		from lms.lms.api import fetch_activity_dates
		from lms.lms.student_view import STAFF_MEMBER_TYPE

		frappe.db.set_value("LMS Enrollment", self.enrollment, "member_type", STAFF_MEMBER_TYPE)
		self._lumi_evidence()
		self.assertEqual(fetch_activity_dates(self.learner.name), [])

	def test_the_first_answer_to_a_scenario_is_the_one_that_counts(self):
		self._as_learner()
		course_learning.submit_scenario(self.lessons["scenario"], 0)
		again = course_learning.submit_scenario(self.lessons["scenario"], 1)
		self.assertEqual(again["score"], 100)
		self.assertEqual(
			frappe.db.get_value(
				"LMS Lesson Evidence", {"lesson": self.lessons["scenario"]}, ["score", "passed"]
			),
			(0, 0),
		)

	def test_starting_a_graded_role_play_again_keeps_its_grade(self):
		self._as_learner()
		enrollment = frappe.get_doc("LMS Enrollment", self.enrollment)
		evidence = course_learning._save_evidence(
			enrollment, self.lessons["roleplay"], "roleplay", status="Grading", passed=0
		)
		frappe.set_user("Administrator")
		course_learning.record_grade(evidence.name, 20, [], "Name the stairs.")
		# A second attempt opens a new conversation; the test stands one in for it.
		session = frappe.new_doc("Flow Session")
		session.name = f"roleplay-again-{self.enrollment}"
		session.db_insert()
		self.addCleanup(frappe.db.delete, "Flow Session", session.name)
		self._as_learner()
		with patch.object(course_learning.openings, "take", return_value=session.name):
			course_learning.start_roleplay(self.lessons["roleplay"])
		self.assertEqual(course_learning._scores(enrollment), [20])

	def test_one_result_per_lesson_even_when_saved_twice(self):
		enrollment = frappe.get_doc("LMS Enrollment", self.enrollment)
		course_learning._save_evidence(enrollment, self.lessons["roleplay"], "roleplay", status="Recorded")
		course_learning._save_evidence(enrollment, self.lessons["roleplay"], "roleplay", status="Recorded")
		self.assertEqual(
			frappe.db.count(
				"LMS Lesson Evidence", {"enrollment": self.enrollment, "lesson": self.lessons["roleplay"]}
			),
			1,
		)

	def test_starting_over_clears_quiz_attempts_too(self):
		quiz = learner.ai_block(self.lessons["quiz"], "quiz")["quiz"]
		frappe.get_doc(
			{
				"doctype": "LMS Quiz Submission",
				"quiz": quiz,
				"course": self.course,
				"member": self.learner.name,
				"passing_percentage": 80,
			}
		).insert()
		course_learning.reset(self.enrollment)
		self.assertFalse(frappe.db.exists("LMS Quiz Submission", {"quiz": quiz, "member": self.learner.name}))

	def test_a_real_score_of_zero_counts_in_the_average(self):
		self._as_learner()
		course_learning.submit_scenario(self.lessons["scenario"], 0)
		frappe.set_user("Administrator")
		self.assertEqual(course_learning.course_summary(self.course)["average_score"], 0)

	def test_a_learner_cannot_make_their_enrollment_a_staff_one(self):
		from lms.lms.student_view import STAFF_MEMBER_TYPE

		self._as_learner()
		enrollment = frappe.get_doc("LMS Enrollment", self.enrollment)
		enrollment.member_type = STAFF_MEMBER_TYPE
		enrollment.save()
		self.assertNotEqual(
			frappe.db.get_value("LMS Enrollment", self.enrollment, "member_type"), STAFF_MEMBER_TYPE
		)

	def test_the_outline_numbers_lessons_as_the_lesson_page_does(self):
		from lms.lms.utils import get_lesson_index

		outline = learner.Outline(self.course)
		self.assertEqual(
			[lesson.number for lesson in outline.lessons],
			[get_lesson_index(lesson.name) for lesson in outline.lessons],
		)
		self.assertEqual(outline.kind(self.lessons["scenario"]), "scenario")
		self.assertTrue(outline.quizzes())
		self.assertEqual(outline.key_ideas(self.lessons["roleplay"])[0]["heading"], "Know two ways out")

	# Guards confirming the course before its lessons are done, now the step sits in the sidebar.
	def test_confirming_the_course_waits_for_every_lesson(self):
		frappe.db.set_value("LMS Course", self.course, "require_acknowledgement", 1)
		self._as_learner()
		self.assertRaises(frappe.ValidationError, course_learning.acknowledge, self.course)
		self.assertFalse(frappe.db.get_value("LMS Enrollment", self.enrollment, "acknowledged_on"))

		frappe.db.set_value("LMS Enrollment", self.enrollment, "progress", 100)
		course_learning.acknowledge(self.course)
		self.assertTrue(frappe.db.get_value("LMS Enrollment", self.enrollment, "acknowledged_on"))

	def test_finish_waits_for_every_other_lesson_and_then_completes_itself(self):
		from lms.lms.doctype.course_lesson.course_lesson import save_progress
		from lms.lms.test_plan_edits import _add_finish

		# A plan no longer adds Finish; a course drafted before still has one.
		self.lessons["finish"] = _add_finish(self.course)

		self._as_learner()
		# Opening Finish early, and the page's timer after it, completes nothing.
		save_progress(self.lessons["finish"], self.course)
		self.assertFalse(self._completed(self.lessons["finish"]))

		frappe.set_user("Administrator")
		others = [name for kind, name in self.lessons.items() if kind != "finish"]
		for lesson in others[:-1]:
			self._create_progress(self.learner.name, self.course, lesson)
		self.assertFalse(self._completed(self.lessons["finish"]))
		# The last lesson completing completes Finish with it.
		self._as_learner()
		# The last one is the quiz; emptied here so it completes without a quiz attempt.
		frappe.db.set_value("Course Lesson", others[-1], "content", None)
		save_progress(others[-1], self.course)
		self.assertTrue(self._completed(self.lessons["finish"]))

	# Guards a learner sent back to an idea because the tutor's own answer key was wrong.
	def test_a_miss_from_a_wrong_key_is_taken_back_once(self):
		evidence = self._lumi_evidence()
		ideas.record_moment(evidence, 0, False)
		ideas.record_moment(evidence, 0, False)

		self.assertTrue(ideas.forgive_miss(evidence, 0, "moment-1"))
		self.assertFalse(ideas.forgive_miss(evidence, 0, "moment-1"))
		entry = ideas.progress(frappe.get_doc("LMS Lesson Evidence", evidence))[0]
		self.assertEqual(entry["misses"], 1)

	# Guards a slow retake: with no session waiting, Start built the brief to look for a lost one and
	# again to open a new one, and each build searches the course material.
	def test_start_builds_the_brief_once_when_no_session_waits(self):
		self._as_learner()
		with (
			patch.object(course_learning.openings, "take", side_effect=lambda *args: args[-1]() and None),
			patch.object(course_learning, "_tutor_brief", return_value="BRIEF") as brief,
			patch.object(course_learning.conversation, "open_tutor") as open_tutor,
			patch.object(course_learning, "_save_evidence"),
			patch.object(course_learning.ideas, "forget_confirmations"),
		):
			open_tutor.return_value.name = "new-session"
			self.assertEqual(course_learning.start_teaching(self.lessons["lumi"]), "new-session")
		brief.assert_called_once()
		self.assertEqual(open_tutor.call_args.args[-1], "BRIEF")

	def _fix_key(self, evidence: str, moment: str, result: dict | None) -> str:
		from frappe.flow.lib.tool import ToolContext

		from lms.lms.ai import tools

		ctx = ToolContext(session_id="key-fix-session", agent="lms/Learning Tutor", user=self.learner.name)
		with (
			patch.object(tools, "_teaching_evidence", return_value=evidence),
			patch.object(tools, "_moment_result", return_value=result),
		):
			return tools.my_key_was_wrong.func(moment=moment, ctx=ctx)

	def _two_misses(self) -> str:
		headings = ("Know two ways out", "Stairs, never the lift", "Meet at the point")
		points = {"points": [{"heading": heading} for heading in headings]}
		course_learning.save_lesson_block(self.lessons["lumi"], None, points)
		evidence = self._lumi_evidence()
		ideas.record_moment(evidence, 0, False)
		ideas.record_moment(evidence, 1, False)
		return evidence

	def _misses(self, evidence: str) -> list[int]:
		state = ideas.progress(frappe.get_doc("LMS Lesson Evidence", evidence))
		return [state[0]["misses"], state[1]["misses"]]

	# Guards a key fix taking back another exercise's miss: the idea is the one the answer carries.
	def test_a_key_fix_takes_back_the_miss_of_its_own_exercise(self):
		from lms.lms.ai import tools

		evidence = self._two_misses()
		missed = {"id": "moment-1", "idea": 0, "correct": False}
		fixed = self._fix_key(evidence, "moment-1", missed)
		# The exercise already shows as right, so a second call must not turn it wrong again.
		again = self._fix_key(evidence, "moment-1", missed)

		self.assertFalse(fixed.startswith(tools.NOT_FIXED))
		self.assertFalse(again.startswith(tools.NOT_FIXED))
		self.assertEqual(self._misses(evidence), [0, 1])

	# Guards real misses taken back one by one with ids that match no exercise, such as a typo.
	def test_a_key_fix_for_an_unknown_exercise_is_refused(self):
		from lms.lms.ai import tools

		evidence = self._two_misses()
		for moment in ("typo-1", "typo-2"):
			self.assertTrue(self._fix_key(evidence, moment, None).startswith(tools.NOT_FIXED))
		self.assertEqual(self._misses(evidence), [1, 1])

	# Guards a real miss taken back through the id of another exercise the learner got right.
	def test_a_key_fix_for_an_exercise_they_got_right_is_refused(self):
		from lms.lms.ai import tools

		evidence = self._two_misses()
		right = {"id": "moment-2", "idea": 0, "correct": True}
		self.assertTrue(self._fix_key(evidence, "moment-2", right).startswith(tools.NOT_FIXED))
		self.assertEqual(self._misses(evidence), [1, 1])

	# Guards the same through a reply exercise: it has no answer key, so its answer has no verdict.
	def test_a_key_fix_for_a_reply_exercise_is_refused(self):
		from lms.lms.ai import tools

		evidence = self._two_misses()
		reply = {"id": "moment-3", "kind": "reply", "idea": 0, "correct": None}
		self.assertTrue(self._fix_key(evidence, "moment-3", reply).startswith(tools.NOT_FIXED))
		self.assertEqual(self._misses(evidence), [1, 1])

	def test_a_key_fix_for_an_exercise_with_no_idea_takes_back_nothing(self):
		from lms.lms.ai import tools

		evidence = self._two_misses()
		no_idea = {"id": "moment-1", "correct": False}
		self.assertFalse(self._fix_key(evidence, "moment-1", no_idea).startswith(tools.NOT_FIXED))
		self.assertEqual(self._misses(evidence), [1, 1])

	def test_the_answer_to_an_exercise_is_read_from_the_session(self):
		from lms.lms.ai import tools

		answer = {"id": "call-b", "kind": "order", "idea": 2, "correct": False}
		messages = [
			'MOMENT_RESULT {"id": "call-a", "note": "mentions call-b"}',
			"MOMENT_RESULT not json call-b",
			f"MOMENT_RESULT {json.dumps(answer)}\n\n[SYSTEM NOTE] One exercise per turn.",
		]
		with (
			patch("frappe.flow.lib.session.sync_with_retry"),
			patch.object(frappe, "get_doc"),
			patch.object(frappe, "get_all", return_value=messages),
		):
			self.assertEqual(tools._moment_result("session-x", "call-b"), answer)
			self.assertIsNone(tools._moment_result("session-x", "call-z"))

	def test_a_lesson_with_lumi_keeps_at_least_three_key_ideas(self):
		lesson = self.lessons["lumi"]
		two = {"points": [{"heading": "Know two ways out"}, {"heading": "Stairs, never the lift"}]}
		with self.assertRaises(frappe.ValidationError):
			course_learning.save_lesson_block(lesson, None, two)
		three = {"points": [*two["points"], {"heading": "Meet at the point"}, {"heading": "  "}]}
		course_learning.save_lesson_block(lesson, None, three)
		self.assertEqual(len(learner.ai_block(lesson, "lumi")["points"]), 3)
