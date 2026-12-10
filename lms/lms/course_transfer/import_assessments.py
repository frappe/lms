"""The quizzes, assignments and exercises of an imported course."""

import json

import frappe

from lms.lms.course_transfer.archive import get_assessment_map, read_json_from_zip


def get_assessment_title(zip_file, assessment_name, assessment_type):
	assessment_map = get_assessment_map()
	doctype = "_".join(assessment_map.get(assessment_type).lower().split(" "))
	assessment_name = "_".join(assessment_name.split(" "))
	file_name = f"assessments/{doctype}_{assessment_name}.json"
	assessment_data = read_json_from_zip(zip_file, file_name)
	return assessment_data.get("title") if assessment_data else None


def replace_assessment_names(zip_file, content):
	assessment_types = ["quiz", "assignment", "program"]
	try:
		content = json.loads(content)
	except (TypeError, ValueError):
		return content
	if not isinstance(content, dict):
		return json.dumps(content, ensure_ascii=False)
	for block in content.get("blocks") or []:
		# Raw iteration (this mutates data in place and re-dumps, so it can't go through
		# get_editorjs_blocks); guard the same shape the helper does.
		if not isinstance(block, dict) or not isinstance(block.get("data"), dict):
			continue
		data = block["data"]
		if block.get("type") in assessment_types:
			data_field = "exercise" if block.get("type") == "program" else block.get("type")
			assessment_name = data.get(data_field)
			assessment_title = get_assessment_title(zip_file, assessment_name, block.get("type"))
			doctype = get_assessment_map().get(block.get("type"))
			current_assessment_name = frappe.db.get_value(doctype, {"title": assessment_title}, "name")
			if current_assessment_name:
				data[data_field] = current_assessment_name
	return json.dumps(content, ensure_ascii=False)


def drop_source_site_authors(data):
	"""An imported row answers to whoever imported it, not to the site it came from.

	`authors` names Users, and the export serialises those child rows. Carried
	across, the Link either does not resolve here -- LinkValidationError out of
	insert(), so no part of the course arrives -- or resolves to an unrelated
	account that happens to share the email, handing it write on content it never
	made while the importer who owns the row cannot edit it. Dropped, the
	AuthoredDocument seed names the importer, the same as for any other new row.
	"""
	data.pop("authors", None)


def create_question_doc(zip_file, file):
	question_data = read_json_from_zip(zip_file, file)
	if question_data:
		drop_source_site_authors(question_data)
		doc = frappe.new_doc("LMS Question")
		doc.update(question_data)
		# nosemgrep: lms-unjustified-ignore-permissions - only System Managers import courses
		doc.insert(ignore_permissions=True)


def add_questions_to_quiz(quiz_doc, questions):
	for question in questions:
		question_detail = question["question_detail"]
		question_name = frappe.db.get_value("LMS Question", {"question": question_detail}, "name")
		if question_name:
			quiz_doc.append("questions", {"question": question_name})


def create_supporting_docs(zip_file):
	for file in zip_file.namelist():
		if file.startswith("assessments/questions/") and file.endswith(".json"):
			create_question_doc(zip_file, file)


def is_assessment_file(file):
	return (
		file.startswith("assessments/")
		and file.endswith(".json")
		and not file.startswith("assessments/questions/")
		and not file.startswith("assessments/test_cases/")
	)


def build_assessment_doc(assessment_data):
	doctype = assessment_data.get("doctype")
	if doctype not in ("LMS Quiz", "LMS Assignment", "LMS Programming Exercise"):
		return
	if frappe.db.exists(doctype, assessment_data.get("name")):
		return

	questions = assessment_data.pop("questions", [])
	test_cases = assessment_data.pop("test_cases", [])
	drop_source_site_authors(assessment_data)
	doc = frappe.new_doc(doctype)
	doc.update(assessment_data)

	if doctype == "LMS Quiz":
		add_questions_to_quiz(doc, questions)
	elif doctype == "LMS Programming Exercise":
		for row in test_cases:
			doc.append(
				"test_cases",
				{
					"input": row["input"],
					"expected_output": row["expected_output"],
					"hidden": row.get("hidden", 0),
				},
			)

	# nosemgrep: lms-unjustified-ignore-permissions - only System Managers import courses
	doc.insert(ignore_permissions=True)


def create_main_assessment_docs(zip_file):
	for file in zip_file.namelist():
		if not is_assessment_file(file):
			continue
		assessment_data = read_json_from_zip(zip_file, file)
		if not assessment_data:
			continue
		assessment_data.pop("lesson", None)
		assessment_data.pop("course", None)
		build_assessment_doc(assessment_data)


def create_assessment_docs(zip_file):
	create_supporting_docs(zip_file)
	create_main_assessment_docs(zip_file)
