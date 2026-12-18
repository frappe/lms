"""The Flow agents Learning uses, and the access learners need to talk to them.

Agents are synced on first use rather than through the `flow_agents` hook: a Flow Agent
needs a Flow Model, and a site has none until an admin adds a provider key.
"""

import frappe
from frappe import _
from frappe.permissions import add_permission, update_permission_property

LEARNER_ROLE = "LMS Student"
# Anyone who builds courses drafts them with AI; Learning checks each course is theirs.
BUILDER_ROLE = "Course Creator"
from lms.lms.permissions import (
	LEARNING_ADMIN_ROLES as ADMIN_ROLES,  # noqa: E402 - one definition of who runs Learning
)
from lms.lms.permissions import is_learning_admin  # noqa: E402

# Flow names an app's agents `<app>/<title>`; sessions open them by that name.
PLAN_DRAFTER = "lms/Learning Plan Drafter"
ROLE_PLAY = "lms/Learning Role-play"
GRADER = "lms/Learning Grader"
TUTOR = "lms/Learning Tutor"
OUTCOME_WRITER = "lms/Learning Outcome Writer"
MATERIAL_FINDER = "lms/Learning Material Finder"
QUESTION_WRITER = "lms/Learning Question Writer"
KEY_IDEA_WRITER = "lms/Learning Key Idea Writer"


def _title(agent: str) -> str:
	"""The title an agent is defined with; Flow adds the `lms/` itself."""
	return agent.split("/", 1)[-1]


def friendly_error(error: str | None) -> str | None:
	"""Model provider errors are long and technical; the ones people hit get a plain sentence."""
	if not error:
		return None
	text = error.lower()
	if "rate limit" in text or "429" in text:
		return _(
			"The AI is busy right now, because the free plan allows only so much each minute. Wait a minute, then try again."
		)
	if "401" in text or "api key" in text or "authentication" in text:
		return _("The AI provider rejected the key. Check the key in Flow Provider, then try again.")
	return _("The AI could not finish this time. Try again in a moment.")


def chat_model() -> str:
	"""The first enabled Flow Model that is not the knowledge base's embedding model."""
	embedding = frappe.db.get_single_value("Flow Knowledge Settings", "embedding_model")
	filters = {"enabled": 1}
	if embedding:
		filters["name"] = ("!=", embedding)
	model = frappe.db.get_value("Flow Model", filters, "name", order_by="creation asc")
	if not model:
		frappe.throw(_not_connected(), title=_("AI Not Connected"))
	return model


def _not_connected() -> str:
	"""Names a place in Learning: Flow's own screens are in the desk, which few people here open."""
	if is_learning_admin():
		return _("AI is not connected yet. Open Home and connect an AI provider.")
	return _("AI is not connected yet. Ask your admin to connect an AI provider.")


def refresh_agents() -> None:
	"""After a migrate: roll out the agents' prompts and tools. A site that has not connected AI
	has no model for them yet; its first AI step makes them, so its migrate goes on without."""
	if not frappe.db.exists("Flow Agent", TUTOR):
		try:
			chat_model()
		except frappe.ValidationError:
			return
	ensure_agents()


def ensure_agents() -> None:
	"""Create or refresh Learning's Flow agents, then limit each to the roles that may use it."""
	from frappe.flow.lib.agent import Agent

	from lms.lms.ai import prompts, tools

	# A new agent starts on the tutor's model, which an admin picked for tool use, when there is one.
	model = frappe.db.get_value("Flow Agent", TUTOR, "model") or chat_model()
	definitions = [
		(
			Agent(
				name=_title(PLAN_DRAFTER),
				model=model,
				description="Drafts a course's lessons from its goal and material.",
				instructions=prompts.PLAN_DRAFTER,
				tools=[tools.search_goal_sources, tools.save_goal_plan],
				max_iterations=30,
				auto_approve=True,
			),
			(BUILDER_ROLE, *ADMIN_ROLES),
		),
		(
			Agent(
				name=_title(TUTOR),
				model=model,
				description="Teaches a learner one to one, starting from what they already know.",
				instructions=prompts.TUTOR,
				tools=[
					tools.search_my_goal_sources,
					tools.begin_exercises,
					tools.show_moment,
					tools.remember_situation,
					tools.judge_reply,
					tools.confirm_idea,
					tools.my_key_was_wrong,
					tools.finish_teaching,
				],
				max_iterations=12,
				auto_approve=True,
			),
			(LEARNER_ROLE, *ADMIN_ROLES),
		),
		(
			Agent(
				name=_title(ROLE_PLAY),
				model=model,
				description="Plays a character in a learning role-play.",
				instructions=prompts.ROLE_PLAY,
				tools=[tools.cover_point],
				max_iterations=4,
				auto_approve=True,
			),
			(LEARNER_ROLE, *ADMIN_ROLES),
		),
		(
			Agent(
				name=_title(GRADER),
				model=model,
				description="Grades a role-play transcript against its rubric.",
				instructions=prompts.GRADER,
				tools=[tools.submit_grade],
				max_iterations=6,
				auto_approve=True,
			),
			("System Manager",),
		),
		(
			Agent(
				name=_title(OUTCOME_WRITER),
				model=model,
				description="Suggests what a course's learners should be able to do, from its material.",
				instructions=prompts.OUTCOME_WRITER,
				tools=[tools.save_suggested_outcome],
				max_iterations=4,
				auto_approve=True,
			),
			(BUILDER_ROLE, *ADMIN_ROLES),
		),
		(
			Agent(
				name=_title(KEY_IDEA_WRITER),
				model=model,
				description="Suggests key ideas a lesson with Lumi does not cover yet, from the course's material.",
				instructions=prompts.KEY_IDEA_WRITER,
				tools=[tools.offer_key_ideas],
				max_iterations=4,
				auto_approve=True,
			),
			(BUILDER_ROLE, *ADMIN_ROLES),
		),
		(
			Agent(
				name=_title(QUESTION_WRITER),
				model=model,
				description="Writes a check's questions again, from the course's key ideas and material.",
				instructions=prompts.QUESTION_WRITER,
				tools=[tools.save_check_questions],
				max_iterations=6,
				auto_approve=True,
			),
			(BUILDER_ROLE, *ADMIN_ROLES),
		),
		(
			Agent(
				name=_title(MATERIAL_FINDER),
				model=model,
				description="Finds web pages to teach a course from, for its author to pick.",
				instructions=prompts.MATERIAL_FINDER,
				tools=[tools.offer_material],
				max_iterations=6,
				auto_approve=True,
			),
			(BUILDER_ROLE, *ADMIN_ROLES),
		),
	]
	for agent, roles in definitions:
		agent.sync()
		doc = frappe.get_doc("Flow Agent", agent.name)
		doc.set("roles", [{"role": role} for role in roles])
		if agent.name == MATERIAL_FINDER:
			_allow_web_search(doc)
		# nosemgrep: lms-unjustified-ignore-permissions - agents are set up by the system at migrate and on first use
		doc.save(ignore_permissions=True)


def _allow_web_search(doc) -> None:
	"""Flow's own web search runs on the Flow server, so it is attached by name, not as an app tool.
	The agent's sync resets its tools, so this runs after every sync."""
	from frappe.flow.tools.builtins import builtin_name

	search = builtin_name("web_search")
	if frappe.db.exists("Flow Tool", search) and not any(row.tool == search for row in doc.tools):
		doc.append("tools", {"tool": search})


# Learners read their own conversations. Learning opens and steers them as the system, after its
# own checks, so a learner never creates or writes one through Flow's API around those checks.
LEARNER_RIGHTS = {"Flow Session": ("read",), "Flow Run": ("read",)}
# Granted to learners before: taken back where a site still has them.
LEARNER_REVOKED = {
	"Flow Session": ("write", "create"),
	"Flow Agent": ("read",),
	"Flow Model": ("read",),
}
# Authors draft and revise courses in sessions of their own.
AUTHOR_ROLES = (BUILDER_ROLE, "Moderator")
AUTHOR_RIGHTS = {
	"Flow Session": ("read", "write", "create"),
	"Flow Run": ("read",),
	"Flow Agent": ("read",),
	"Flow Model": ("read",),
}
OWNED = ("Flow Session", "Flow Run")


def ensure_learner_access() -> None:
	"""Without desk access, let authors hold Flow sessions of their own, and learners read the
	sessions Learning opens for them."""
	if not frappe.db.exists("DocType", "Flow Session"):
		return  # a framework without Flow has nothing to open up; Learning still installs
	_grant(LEARNER_ROLE, LEARNER_RIGHTS)
	for role in AUTHOR_ROLES:
		_grant(role, AUTHOR_RIGHTS)
	if frappe.db.exists("Role", LEARNER_ROLE):
		for doctype, ptypes in LEARNER_REVOKED.items():
			if _has_row(doctype, LEARNER_ROLE):
				for ptype in ptypes:
					update_permission_property(doctype, LEARNER_ROLE, 0, ptype, 0)


def _grant(role: str, rights: dict[str, tuple[str, ...]]) -> None:
	if not frappe.db.exists("Role", role):
		return
	for doctype, ptypes in rights.items():
		if not _has_row(doctype, role):
			add_permission(doctype, role, 0, "read")
		for ptype in ptypes:
			update_permission_property(doctype, role, 0, ptype, 1)
		if doctype in OWNED:
			update_permission_property(doctype, role, 0, "if_owner", 1)


def _has_row(doctype: str, role: str) -> bool:
	return bool(frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": role, "permlevel": 0}))
