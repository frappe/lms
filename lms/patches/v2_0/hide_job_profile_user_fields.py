import frappe

# The old job-portal profile on User. Nothing reads them; the data stays until a later release.
JOB_PROFILE_FIELDS = (
	"dream_companies",
	"attire",
	"collaboration",
	"role",
	"location_preference",
	"time",
	"company_type",
	"preferred_location",
	"hide_private",
	"education",
	"work_experience",
	"internship",
	"preferred_functions",
	"preferred_industries",
	"skill",
	"college",
)


def execute() -> None:
	frappe.db.set_value("Custom Field", {"dt": "User", "fieldname": ("in", JOB_PROFILE_FIELDS)}, "hidden", 1)
	frappe.clear_cache(doctype="User")
