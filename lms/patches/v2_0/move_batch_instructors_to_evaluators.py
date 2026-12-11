import frappe


def execute() -> None:
	batch_instructors = frappe.get_all(
		"Course Instructor",
		{
			"parenttype": "LMS Batch",
		},
		["name", "instructor", "parent"],
	)

	for instructor in batch_instructors:
		# nosemgrep: lms-exists-then-insert - a one-off patch; Evaluator Schedule autonames from `evaluator`, so a duplicate fails on the PK
		if not frappe.db.exists(
			"Evaluator Schedule",
			{
				"evaluator": instructor.instructor,
			},
		):
			doc = frappe.new_doc("Evaluator Schedule")
			doc.evaluator = instructor.instructor
			doc.insert()
