import frappe
from frappe.utils import add_to_date, now_datetime

# One agent per step of building a course, before the Course Builder took every step over.
AGENTS = (
	"lms/Learning Plan Drafter",
	"lms/Learning Outcome Writer",
	"lms/Learning Key Idea Writer",
	"lms/Learning Question Writer",
	"lms/Learning Material Finder",
)


def execute():
	"""Switch the old author agents off. Not deleted: deleting an agent deletes its sessions.
	One still working on a step is left on, so the step finishes; nothing opens a new one."""
	# Flow came with Frappe 16.60.0. A site on an earlier version-16 has no agents to switch off.
	if not frappe.db.table_exists("Flow Agent"):
		return
	for name in AGENTS:
		if not frappe.db.get_value("Flow Agent", name, "enabled"):
			continue
		if _still_running(name):
			print(f"Left the Flow Agent {name} on: a step is still running on it.")
			continue
		doc = frappe.get_doc("Flow Agent", name)
		doc.enabled = 0
		# Saved, not set in the database: Flow keeps a cache of enabled agents that a save clears.
		# nosemgrep: lms-unjustified-ignore-permissions - a patch runs as the system, on Learning's own agents
		doc.save(ignore_permissions=True)


def _still_running(agent: str) -> bool:
	run, session = frappe.qb.DocType("Flow Run"), frappe.qb.DocType("Flow Session")
	return bool(
		frappe.qb.from_(run)
		.join(session)
		.on(run.session == session.name)
		.select(run.name)
		.where(
			(session.agent == agent)
			& (
				(run.status == "Paused")
				# Running for longer than a step can last: left behind by a worker that died.
				| ((run.status == "Running") & (run.modified > add_to_date(now_datetime(), hours=-6)))
			)
		)
		.limit(1)
		.run()
	)
