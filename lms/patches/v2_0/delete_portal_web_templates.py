import frappe

TEMPLATES = (
	"Course Cards",
	"Courses Enrolled",
	"LMS Statistics",
	"Multiple Testimonials",
	"Recently Published Courses",
)


def execute() -> None:
	"""The portal Web Templates are gone, and a page block that names one fails the whole page.
	Such blocks are removed from their pages, and each removal is logged for the site's admin."""
	blocks = frappe.get_all(
		"Web Page Block",
		{"web_template": ("in", TEMPLATES), "parenttype": "Web Page"},
		["name", "parent", "web_template"],
	)
	for block in blocks:
		frappe.db.delete("Web Page Block", block.name)
	if blocks:
		removed = "\n".join(f"{block.parent}: {block.web_template}" for block in blocks)
		frappe.log_error(
			"Learning removed portal blocks from web pages",
			f"These Web Template blocks no longer exist, so they were removed from their pages:\n{removed}",
		)
	for name in TEMPLATES:
		frappe.db.delete("Web Template Field", {"parent": name})
		frappe.db.delete("Web Template", name)
