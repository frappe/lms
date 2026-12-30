# Copyright (c) 2026, Frappe and Contributors
# See license.txt

from unittest.mock import patch

import frappe

from lms.lms import home
from lms.lms.ai import api, connect, conversation, setup
from lms.lms.test_helpers import BaseTestUtils

OPENROUTER = ["openrouter/anthropic/claude-haiku-5.5", "openrouter/google/gemini-embedding-001"]


class TestAISearchSetup(BaseTestUtils):
	"""One key is all an admin gives: chat alone makes AI ready, and search comes on its own."""

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		frappe.cache.delete_value(connect.SEARCH_TRIED_KEY)
		self.embedding = frappe.db.get_single_value("Flow Knowledge Settings", "embedding_model")
		frappe.db.set_single_value("Flow Knowledge Settings", "embedding_model", None)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Flow Knowledge Settings", "embedding_model", self.embedding)
		frappe.cache.delete_value(connect.SEARCH_TRIED_KEY)
		super().tearDown()

	def test_a_chat_model_alone_makes_ai_ready(self):
		with patch.object(setup, "chat_model", return_value="Claude Haiku 5.5"):
			state = connect.status()
		self.assertTrue(state["ready"])
		self.assertFalse(state["search"])

	def test_search_is_set_up_from_a_key_flow_already_holds(self):
		with (
			patch.object(connect, "_search_providers", return_value=["openrouter"]),
			patch.object(connect, "_provider_models", return_value=OPENROUTER),
			patch.object(
				connect, "_add_model", return_value={"name": "Gemini Embedding 001", "check": {"ok": True}}
			) as add_model,
			patch.object(connect, "_set_embedding") as set_embedding,
		):
			self.assertEqual(connect.ensure_search(), "Gemini Embedding 001")
		add_model.assert_called_once_with("openrouter", "google/gemini-embedding-001", False)
		set_embedding.assert_called_once_with("Gemini Embedding 001")

	def test_search_that_found_no_way_in_waits_before_trying_again(self):
		with (
			patch.object(connect, "_search_providers", return_value=["openrouter"]),
			patch.object(connect, "_provider_models", return_value=OPENROUTER) as models,
			patch.object(connect, "_add_model", return_value={"check": {"reason": "failed"}}),
		):
			self.assertIsNone(connect.ensure_search())
			self.assertIsNone(connect.ensure_search())
		models.assert_called_once()

	def test_providers_that_can_search_come_first_then_frappe_clouds_gateway(self):
		with (
			patch.object(connect.frappe, "get_all", return_value=["anthropic", "grove", "openrouter"]),
			patch.object(connect, "setup_chat_model", return_value=None),
		):
			self.assertEqual(connect._search_providers(None), ["openrouter", "grove"])

	def test_a_course_creator_can_read_whether_ai_is_on(self):
		creator = self._create_user("ai.creator@example.com", "AI", "Creator", ["Course Creator"])
		frappe.set_user(creator.name)
		with patch.object(setup, "chat_model", return_value="Claude Haiku 5.5"):
			self.assertTrue(api.ai_status()["ready"])

	def test_an_admin_who_teaches_nothing_sees_the_sites_courses(self):
		author = self._create_user("site.author@example.com", "Site", "Author", ["Course Creator"])
		admin = self._create_user("site.admin@example.com", "Site", "Admin", ["Moderator"])
		course = self._create_course(title="Someone Else's Course", instructor=author.name)
		frappe.set_user(admin.name)
		state = home.admin_home()
		self.assertEqual(state["scope"], "site")
		self.assertIn(course.name, [item["name"] for item in state["items"]])
		self.assertIsNone(state["resume"])

	# Guards the admin home showing drafts while published courses sat on the next page.
	def test_the_sites_drafts_show_only_when_nothing_is_published(self):
		author = self._create_user("site.author2@example.com", "Site", "Author", ["Course Creator"])
		admin = self._create_user("site.admin2@example.com", "Site", "Admin", ["Moderator"])
		live = self._create_course(title="A Published Course", instructor=author.name)
		frappe.db.set_value("LMS Course", live.name, "published", 1)
		draft = self._create_course(title="A Newer Draft", instructor=author.name)
		frappe.db.set_value("LMS Course", draft.name, "published", 0)
		frappe.set_user(admin.name)
		with patch.object(home, "_batch_items", return_value=[]):
			courses = [item["name"] for item in home.admin_home()["items"] if item["type"] == "Course"]
			self.assertIn(live.name, courses)
			self.assertNotIn(draft.name, courses)

			frappe.db.set_value("LMS Course", {"published": 1}, "published", 0)
			courses = [item["name"] for item in home.admin_home()["items"] if item["type"] == "Course"]
			self.assertIn(draft.name, courses)

	def test_a_learners_conversation_is_theirs_but_opened_by_the_system(self):
		learner = self._create_user("ai.learner@example.com", "AI", "Learner", ["LMS Student"])
		frappe.set_user(learner.name)
		opened_as, briefed_as, owners = [], [], []
		session = frappe._dict(name="S1", chat=lambda brief: briefed_as.append(frappe.session.user))

		def new_session(agent, **kwargs):
			opened_as.append(frappe.session.user)
			return session

		with (
			patch("frappe.flow.lib.session.new_session", side_effect=new_session),
			patch.object(
				frappe.db, "set_value", side_effect=lambda dt, name, field, value, **kw: owners.append(value)
			),
		):
			conversation.learner_session(setup.TUTOR, "A lesson", learner.name, "BRIEF")
		self.assertEqual(opened_as, ["Administrator"])
		self.assertEqual(briefed_as, ["Administrator"])
		self.assertEqual(owners, [learner.name])
		self.assertEqual(session.owner, learner.name)
		self.assertEqual(frappe.session.user, learner.name)

	def test_learners_read_their_conversations_but_cannot_start_or_steer_one(self):
		setup.ensure_learner_access()
		learner = self._create_user("ai.reader@example.com", "AI", "Reader", ["LMS Student"])
		frappe.set_user(learner.name)
		self.assertFalse(frappe.has_permission("Flow Session", "create"))
		self.assertFalse(frappe.has_permission("Flow Agent", "read"))

	def test_authors_still_open_sessions_of_their_own(self):
		setup.ensure_learner_access()
		author = self._create_user("ai.author@example.com", "AI", "Author", ["Course Creator"])
		frappe.set_user(author.name)
		self.assertTrue(frappe.has_permission("Flow Session", "create"))
		self.assertTrue(frappe.has_permission("Flow Agent", "read"))

	def test_a_learners_reply_is_sent_as_the_system_and_they_are_put_back(self):
		learner = self._create_user("ai.replier@example.com", "AI", "Replier", ["LMS Student"])
		frappe.set_user(learner.name)
		seen = []
		with patch(
			"frappe.flow.api.api.run", side_effect=lambda s, m: seen.append(frappe.session.user) or {}
		):
			conversation.send_reply("S1", "hello")
		self.assertEqual(seen, ["Administrator"])
		self.assertEqual(frappe.session.user, learner.name)

	def test_someone_elses_conversation_cannot_be_answered(self):
		learner = self._create_user("ai.other@example.com", "AI", "Other", ["LMS Student"])
		frappe.set_user(learner.name)
		with patch("frappe.flow.api.api.run") as run:
			for reply in (conversation.lesson_reply, conversation.roleplay_reply):
				self.assertRaises(frappe.PermissionError, reply, "not-theirs", "hello")
		run.assert_not_called()

	def test_status_hands_search_setup_to_a_job_that_commits(self):
		admin = self._create_user("ai.admin@example.com", "AI", "Admin", ["Moderator"])
		frappe.set_user(admin.name)
		with (
			patch.object(setup, "chat_model", return_value="Claude Haiku 5.5"),
			patch.object(frappe, "enqueue") as enqueue,
			patch.object(connect, "ensure_search") as ensure_search,
		):
			api.ai_status()
		ensure_search.assert_not_called()
		self.assertEqual(enqueue.call_args.args[0], "lms.lms.ai.connect.ensure_search")
