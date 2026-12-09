import frappe


def execute():
	batch_instructors = frappe.get_all(
		"Course Instructor",
		{
			"parenttype": "LMS Batch",
		},
		["name", "instructor", "parent"],
	)

	for instructor in batch_instructors:
		if not frappe.db.exists(
			"Evaluator Schedule",
			{
				"evaluator": instructor.instructor,
			},
		):
			doc = frappe.new_doc("Evaluator Schedule")
			doc.evaluator = instructor.instructor
			doc.insert()
