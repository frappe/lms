import frappe

AGENT = "lms/Learning Queries"


def execute() -> None:
	"""Ask Lumi, the course question chat, is gone, and Learning no longer keeps its Flow agent
	up to date. A site where nobody used it loses the agent; one with chats keeps it, so the
	chats still open."""
	if not frappe.db.exists("Flow Agent", AGENT):
		return
	if frappe.db.exists("Flow Session", {"agent": AGENT}):
		print(f"Kept the Flow Agent {AGENT}: learners have chats with it.")
		return
	# nosemgrep: lms-unjustified-ignore-permissions - a patch runs as the system, removing Learning's own agent
	frappe.delete_doc("Flow Agent", AGENT, ignore_permissions=True, force=True)
