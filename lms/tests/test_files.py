import base64
import json
import os
from unittest.mock import patch

import frappe
from frappe.core.doctype.file.utils import find_file_by_url
from frappe.utils import add_days, now_datetime

from lms.job.doctype.job_opportunity.job_opportunity import save_job_opportunity
from lms.lms.doctype.course_lesson import course_lesson
from lms.lms.doctype.course_lesson.course_lesson import (
	serve_resource,
)
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import save_own_submission
from lms.lms.doctype.lms_question.lms_question import serve_question_resource
from lms.lms.doctype.lms_settings.lms_settings import send_contact_us_email
from lms.lms.files import prepare_inline_images, validate_image
from lms.lms.lessons.files import _resolve_lesson_references
from lms.lms.quizzes.question_media import _resolve_question_references
from lms.tests.test_helpers import BaseTestUtils

PNG = base64.b64decode(
	"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)

# --- what must keep working ----------------------------------------------


ONE_PIXEL_PNG = base64.b64decode(
	"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M8AAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
)


class TestServeResource(BaseTestUtils):
	"""Private lesson and question media are served to the people of the course that cites them,
	never because a URL was pasted somewhere the caller controls."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.author = cls._user("Media Author", "LMS Instructor")
		cls.attacker = cls._user("Media Attacker", "LMS Instructor")
		cls.student = cls._user("Media Student")
		cls.outsider = cls._user("Media Outsider")
		cls.victim = cls._user("Media Victim")
		cls.course = cls._course_with_lessons(cls.author)
		cls.other_course = cls._course_with_lessons(cls.attacker)
		cls._create_enrollment(cls.student, cls.course.name)
		cls.lesson_file = cls.private_file(cls.author, f"notes-{cls.course.name}.txt")
		cls.cite(cls.course.lesson, cls.lesson_file)
		attached = {"attached_to_doctype": "Course Lesson", "attached_to_name": cls.course.lesson}
		frappe.db.set_value("File", {"file_url": cls.lesson_file}, attached)
		questions = cls._create_quiz_questions()
		cls.question = questions[0].name
		cls._set_authors("LMS Question", cls.question, [cls.author])
		cls.question_file = cls.private_file(cls.author, f"prompt-{cls.course.name}.png")
		frappe.db.set_value("LMS Question", cls.question, "question", f'<img src="{cls.question_file}">')
		cls.quiz = cls._create_quiz(questions, title=f"Media Quiz {cls.course.name}").name
		cls._place_in_lesson(cls.course.name, "LMS Quiz", cls.quiz)

	@classmethod
	def private_file(cls, owner, file_name):
		frappe.set_user(owner)
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": file_name,
				"is_private": 1,
				"content": f"{owner} {file_name}".encode(),
			}
		).insert(ignore_permissions=True)
		frappe.set_user("Administrator")
		cls.addClassCleanup(lambda: os.path.exists(file.get_full_path()) and os.remove(file.get_full_path()))
		return file.file_url

	@classmethod
	def cite(cls, lesson, url):
		content = json.dumps({"blocks": [{"type": "upload", "data": {"file_url": url}}]})
		frappe.db.set_value("Course Lesson", lesson, "content", content)

	def served(self, user, url, serve=serve_resource):
		frappe.set_user(user)
		try:
			with patch.object(course_lesson, "_serve_private_file", return_value="served"):
				return serve(url) == "served"
		except frappe.PermissionError:
			return False
		finally:
			frappe.set_user("Administrator")

	def test_a_lesson_file_reaches_only_the_people_of_its_course(self):
		self.assertTrue(self.served(self.student, self.lesson_file))
		self.assertTrue(self.served(self.author, self.lesson_file))
		self.assertFalse(self.served(self.outsider, self.lesson_file))

	def test_citing_another_users_file_grants_nothing(self):
		"""Embedding the author's URL in one's own lesson, or a URL that differs only in case."""
		self.cite(self.other_course.lesson, self.lesson_file)
		self.assertFalse(self.served(self.attacker, self.lesson_file))
		secret = self.private_file(self.victim, f"Notes-{self.course.name}.txt")
		self.assertEqual(secret.lower(), self.lesson_file.lower())
		self.assertNotEqual(secret, self.lesson_file)
		self.assertFalse(self.served(self.student, secret))

	def test_a_file_is_looked_for_only_in_what_its_uploader_wrote(self):
		self.cite(self.other_course.lesson, self.lesson_file)
		lessons = {ref.lesson for ref in _resolve_lesson_references(self.lesson_file)}
		self.assertIn(self.course.lesson, lessons)
		self.assertNotIn(self.other_course.lesson, lessons)
		other_question = self._create_quiz_questions()[0].name
		frappe.db.set_value(
			"LMS Question",
			other_question,
			{"question": f'<img src="{self.question_file}">', "owner": self.attacker},
		)
		questions = {ref.question for ref in _resolve_question_references(self.question_file)}
		self.assertEqual(questions, {self.question})

	def test_a_lesson_cannot_newly_cite_a_moderators_file(self):
		"""A Moderator authors every course, so a citation alone would vouch for their file."""
		moderator = self._user("Media Moderator", "Moderator")
		secret = self.private_file(moderator, f"payroll-{self.course.name}.txt")
		frappe.set_user(self.attacker)
		lesson = frappe.get_doc("Course Lesson", self.other_course.lesson)
		lesson.content = json.dumps({"blocks": [{"type": "upload", "data": {"file_url": secret}}]})
		with self.assertRaises(frappe.PermissionError):
			lesson.save()
		frappe.set_user(moderator)
		lesson = frappe.get_doc("Course Lesson", self.other_course.lesson)
		lesson.content = json.dumps({"blocks": [{"type": "upload", "data": {"file_url": secret}}]})
		lesson.save()
		frappe.set_user(self.attacker)
		lesson = frappe.get_doc("Course Lesson", self.other_course.lesson)
		lesson.title = "Renamed"
		lesson.save()
		self.assertTrue(self.served(self.attacker, secret))

	def test_a_lesson_or_question_cannot_newly_cite_a_colleagues_unrelated_file(self):
		"""The colleague authors the course, or is named an author, so a citation would vouch."""
		notes = self.private_file(self.author, f"private-{self.course.name}.txt")
		editor = self._user("Media Editor", "LMS Instructor")
		course = frappe.get_doc("LMS Course", self.course.name)
		course.append("instructors", {"instructor": editor})
		course.save()
		frappe.set_user(editor)
		lesson = frappe.get_doc("Course Lesson", self.course.lesson)
		stored = lesson.content
		lesson.content = json.dumps({"blocks": [{"type": "upload", "data": {"file_url": notes}}]})
		with self.assertRaises(frappe.PermissionError):
			lesson.save()
		lesson = frappe.get_doc("Course Lesson", self.course.lesson)
		lesson.instructor_content = stored
		lesson.save()
		for url, refused in ((notes, True), (self.private_file(editor, f"own-{editor}.txt"), False)):
			frappe.set_user(editor)
			question = frappe.new_doc("LMS Question")
			question.update({"question": f'<p>See</p><img src="{url}">', "type": "Open Ended"})
			question.set("authors", [{"author": self.author}, {"author": editor}])
			with self.subTest(url=url):
				if refused:
					self.assertRaises(frappe.PermissionError, question.insert)
				else:
					question.insert()

	def test_a_url_cited_before_its_file_exists_is_not_served(self):
		url = f"/private/files/later-{self.course.name}.txt"
		self.cite(self.course.lesson, url)
		question = self._create_quiz_questions()[0].name
		frappe.db.set_value(
			"LMS Question", question, {"question": f'<img src="{url}">', "owner": self.author}
		)
		self.assertEqual(self.private_file(self.author, os.path.basename(url)), url)
		self.assertEqual(_resolve_question_references(url), [])
		self.assertFalse(self.served(self.author, url))
		self.cite(self.course.lesson, url)
		self.assertTrue(self.served(self.author, url))

	def test_an_evaluator_reaches_no_file_of_a_course_they_do_not_teach(self):
		evaluator = self._user("Media Evaluator", "LMS Evaluator")
		secret = self.private_file(self.author, f"answer-key-{self.course.name}.txt")
		attached = {"attached_to_doctype": "Course Lesson", "attached_to_name": self.course.lesson}
		frappe.db.set_value(
			"File", {"file_url": secret}, {**attached, "attached_to_field": "instructor_content"}
		)
		frappe.db.set_value("Course Lesson", self.course.lesson, "include_in_preview", 1)
		for user, reached in ((evaluator, False), (self.author, True)):
			frappe.set_user(user)
			listed = frappe.get_list("File", {"file_url": secret}, pluck="file_url")
			with self.subTest(user=user):
				self.assertEqual(bool(find_file_by_url(secret)), reached)
				self.assertEqual(listed, [secret] if reached else [])
		frappe.set_user(evaluator)
		own_row = frappe.new_doc("File", file_name="mine.txt", file_url=secret, is_private=1)
		own_row.name = frappe.generate_hash(length=10)
		own_row.db_insert()
		self.assertFalse(frappe.get_doc("File", own_row.name).is_downloadable())

	def test_a_question_image_reaches_the_quiz_learners_once_the_quiz_opens(self):
		serve = serve_question_resource
		self.assertTrue(self.served(self.student, self.question_file, serve))
		self.assertFalse(self.served(self.outsider, self.question_file, serve))
		secret = self.private_file(self.victim, f"secret-{self.course.name}.png")
		frappe.db.set_value("LMS Question", self.question, "question", f'<img src="{secret}">')
		self.assertFalse(self.served(self.student, secret, serve))
		frappe.db.set_value(
			"LMS Quiz", self.quiz, {"enable_scheduling": 1, "schedule_start": add_days(now_datetime(), 1)}
		)
		frappe.db.set_value("LMS Question", self.question, "question", f'<img src="{self.question_file}">')
		self.assertFalse(self.served(self.student, self.question_file, serve))
		self.assertTrue(self.served(self.author, self.question_file, serve))

	def test_only_a_file_kept_in_private_files_is_served(self):
		"""A File may hold an external URL; its path says nothing about this site's disk."""
		url = f"https://files.example.com/private/notes-{self.course.name}.txt"
		frappe.set_user(self.author)
		frappe.new_doc("File", file_name="notes.txt", file_url=url, is_private=1).insert()
		frappe.set_user("Administrator")
		self.cite(self.course.lesson, url)
		frappe.db.set_value("LMS Question", self.question, "question", f'<img src="{url}">')
		for serve in (serve_resource, serve_question_resource):
			with self.subTest(serve=serve.__name__), self.assertRaises(frappe.ValidationError):
				self.served(self.author, url, serve)

	def test_a_question_file_keeps_the_type_it_is_stored_as(self):
		frappe.db.set_value("File", {"file_url": self.question_file}, "file_name", "prompt.html")
		frappe.set_user(self.student)
		with patch.object(course_lesson, "_serve_private_file") as serve:
			serve_question_resource(self.question_file)
		stored_name = os.path.basename(self.question_file)
		serve.assert_called_once_with(f"/files/{stored_name}", stored_name)

	def test_a_question_serves_no_file_whose_name_differs_only_in_case(self):
		secret = self.private_file(self.victim, f"Prompt-{self.course.name}.png")
		self.assertEqual(secret.lower(), self.question_file.lower())
		frappe.db.set_value("LMS Question", self.question, "question", f'<img src="{secret}">')
		self.assertFalse(self.served(self.author, secret, serve_question_resource))

	def test_a_citation_is_read_as_frappe_stores_it(self):
		notes = self.private_file(self.author, f"stored-{self.course.name}.txt")
		frappe.set_user(self.attacker)
		question = frappe.new_doc("LMS Question")
		question.update({"question": f"<p>{notes.replace('files', '<x>files')}</p>", "type": "Open Ended"})
		question.set("authors", [{"author": self.author}, {"author": self.attacker}])
		self.assertRaises(frappe.PermissionError, question.insert)

	def test_an_explanation_image_waits_until_answers_are_shown(self):
		frappe.db.set_value(
			"LMS Question", self.question, {"question": "No image", "explanation_1": self.question_file}
		)
		frappe.db.set_value("LMS Quiz", self.quiz, "show_answers", 0)
		self.assertFalse(self.served(self.student, self.question_file, serve_question_resource))
		frappe.db.set_value("LMS Quiz", self.quiz, "show_answers", 1)
		self.assertTrue(self.served(self.student, self.question_file, serve_question_resource))


class TestPrivateFileReattach(BaseTestUtils):
	def setUp(self):
		super().setUp()
		self.hash = frappe.generate_hash(length=8).lower()
		self.victim = self._create_user(f"pfr-v-{self.hash}@example.com", "Vic", "Tim", ["LMS Student"]).name
		self.student = self._create_user(
			f"pfr-s-{self.hash}@example.com", "Sam", "Student", ["LMS Student"]
		).name
		self.assignment = self._create_assignment(f"PFR Assignment {self.hash}").name
		# A learner answers only an assignment a course of theirs places.
		instructor = self._create_user(f"pfr-i-{self.hash}@example.com", "In", "Str", ["LMS Instructor"]).name
		course = self._create_course(title=f"PFR Course {self.hash}", instructor=instructor).name
		self._place_in_lesson(course, "LMS Assignment", self.assignment)
		self._create_enrollment(self.student, course)

	def _upload(self, owner, file_name, content=None):
		frappe.set_user(owner)
		# nosemgrep: lms-unjustified-ignore-permissions - stands in for upload_file, which owns the row the same way
		file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": file_name,
				"is_private": 1,
				"content": content or f"{owner} {file_name} {self.hash}".encode(),
			}
		).insert(ignore_permissions=True)
		self.addCleanup(self._remove_from_disk, file.get_full_path())
		frappe.set_user("Administrator")
		return file

	@staticmethod
	def _remove_from_disk(path):
		if os.path.exists(path):
			os.remove(path)

	def _stored(self, file):
		return frappe.db.get_value(
			"File", file.name, ["attached_to_doctype", "attached_to_name", "is_private"], as_dict=True
		)

	def _student_can_read(self, file):
		return frappe.has_permission("File", "read", doc=frappe.get_doc("File", file.name), user=self.student)

	def _submit(self, answer="<p>answer</p>", assignment_attachment=None):
		frappe.set_user(self.student)
		try:
			name = save_own_submission(self.assignment, answer, assignment_attachment)
		finally:
			frappe.set_user("Administrator")
		return frappe.get_doc("LMS Assignment Submission", name)

	def _submit_answer_image(self, src):
		return self._submit(answer=f'<p>answer</p><img src="{src}">')

	def test_answer_image_cannot_adopt_another_users_unattached_file(self):
		secret = self._upload(self.victim, f"secret-{self.hash}.txt")

		self._submit_answer_image(secret.file_url)

		self.assertFalse(self._stored(secret).attached_to_doctype)
		self.assertFalse(self._student_can_read(secret))

	def test_attachment_cannot_name_another_users_file(self):
		secret = self._upload(self.victim, f"secret-{self.hash}.txt")

		with self.assertRaises(frappe.PermissionError):
			self._submit(assignment_attachment=secret.file_url)

		self.assertFalse(self._stored(secret).attached_to_doctype)

	def _post_job(self, **values):
		frappe.set_user(self.student)
		details = {
			"job_title": f"Job {self.hash}",
			"location": "Remote",
			"type": "Full Time",
			"description": "A job.",
			"company_name": f"Company {self.hash}",
			"company_website": "https://example.com",
			"company_email_address": self.student,
			"company_logo": "https://example.com/logo.png",
			"country": frappe.db.get_value("Country", {}, "name"),
			**values,
		}
		# The "New job alert" email is not under test, and premailer logs CSS
		# warnings to stderr the first time it renders one.
		try:
			with patch("frappe.email.doctype.notification.notification.evaluate_alert"):
				name = save_job_opportunity("new", details)
		finally:
			frappe.set_user("Administrator")
		return frappe.get_doc("Job Opportunity", name)

	def test_company_logo_cannot_publish_another_users_file(self):
		secret = self._upload(self.victim, f"logo-{self.hash}.png")

		with self.assertRaises(frappe.PermissionError):
			self._post_job(company_logo=secret.file_url)

		self.assertEqual(self._stored(secret).is_private, 1)

	def test_a_private_course_image_is_moved_to_the_public_folder(self):
		# A learner's file becomes public only when its content is a picture too.
		file = self._upload(self.student, f"own-{self.hash}.png", PNG)
		frappe.set_user(self.student)
		public_url = validate_image(file.file_url)
		frappe.set_user("Administrator")
		self.assertFalse(public_url.startswith("/private/"))
		self.assertTrue(os.path.exists(frappe.get_doc("File", file.name).get_full_path()))

	def test_a_learners_copy_of_a_file_leaves_the_other_persons_where_it_is(self):
		"""v16 moves the file of every row with the same bytes."""
		image, notes = (
			self._upload(self.victim, f"theirs-{self.hash}.png", PNG + self.hash.encode()),
			self._upload(self.victim, f"theirs-{self.hash}.txt"),
		)
		copy = self._upload(self.student, f"mine-{self.hash}.png", PNG + self.hash.encode())
		self.assertNotEqual(copy.file_url, image.file_url)
		frappe.set_user(self.student)
		self.assertTrue(validate_image(copy.file_url).startswith("/files/"))
		upload = frappe.new_doc("File", file_name=f"mine-{self.hash}.txt", content=notes.get_content())
		upload.insert()
		self.assertTrue(upload.is_private and upload.file_url.startswith("/private/files/"))
		frappe.set_user("Administrator")
		for file in (image, notes):
			with self.subTest(file=file.file_name):
				stored = frappe.get_doc("File", file.name)
				self.assertEqual((stored.file_url, stored.is_private), (file.file_url, 1))
				self.assertTrue(stored.exists_on_disk())

	def test_a_file_with_only_the_name_of_an_image_stays_private(self):
		file = self._upload(self.student, f"fake-{self.hash}.png")
		frappe.set_user(self.student)
		self.assertEqual(validate_image(file.file_url), file.file_url)
		self.assertEqual(self._stored(file).is_private, 1)

	def test_only_an_image_is_made_public(self):
		file = self._upload(self.student, f"notes-{self.hash}.txt")
		frappe.set_user(self.student)
		self.assertEqual(validate_image(file.file_url), file.file_url)
		self.assertEqual(self._stored(file).is_private, 1)

	def test_course_image_cannot_name_another_users_file(self):
		creator = self._create_user(
			f"pfr-c-{self.hash}@example.com", "Cy", "Creator", ["LMS Instructor"]
		).name
		secret = self._upload(self.victim, f"cover-{self.hash}.png")
		course = frappe.get_doc(
			{
				"doctype": "LMS Course",
				"title": f"PFR Course {self.hash}",
				"short_introduction": "Intro",
				"description": "Description",
				"image": secret.file_url,
				"instructors": [{"instructor": creator}],
			}
		)

		frappe.set_user(creator)
		with self.assertRaises(frappe.PermissionError):
			course.insert()
		frappe.set_user("Administrator")

		self.assertEqual(self._stored(secret).is_private, 1)


CONTACT_ADDRESS = "support@example.com"


PNG = b"\x89PNG\r\n\x1a\n"


class ContactUsTestCase(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.sender = cls._create_user(
			f"contact.sender.{frappe.generate_hash(length=8)}@example.com",
			"Contact",
			"Sender",
			["LMS Student"],
		)
		cls.other = cls._create_user(
			f"contact.other.{frappe.generate_hash(length=8)}@example.com",
			"Contact",
			"Other",
			["LMS Student"],
		)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _file(self, owner, file_name=None, content=PNG, is_private=1):
		frappe.set_user(owner)
		doc = frappe.new_doc("File")
		doc.file_name = file_name or f"probe-{frappe.generate_hash(length=8)}.png"
		doc.is_private = is_private
		doc.content = content
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		doc.save(ignore_permissions=True)
		frappe.set_user("Administrator")
		return doc


class TestPrepareInlineImages(ContactUsTestCase):
	"""An image only reaches the recipient if the mail carries its bytes."""

	def test_a_file_the_sender_cannot_read_keeps_its_src(self):
		file = self._file(self.other.name)
		frappe.set_user(self.sender.name)

		body, images = prepare_inline_images(f'<img src="{file.file_url}">')
		self.assertIn(f'src="{file.file_url}"', body)
		self.assertNotIn("embed=", body)
		self.assertEqual(images, [])


class TestSendContactUsEmail(ContactUsTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.previous_contact = frappe.db.get_single_value("LMS Settings", "contact_us_email")

	@classmethod
	def tearDownClass(cls):
		frappe.db.set_single_value("LMS Settings", "contact_us_email", cls.previous_contact)
		super().tearDownClass()

	def setUp(self):
		super().setUp()
		frappe.db.set_single_value("LMS Settings", "contact_us_email", CONTACT_ADDRESS)

	def _send(self, subject, content):
		with patch("frappe.sendmail") as sendmail:
			name = send_contact_us_email(subject, content)
		return name, sendmail.call_args.kwargs

	def test_the_recipient_comes_from_settings_not_the_caller(self):
		frappe.set_user(self.sender.name)
		_name, sent = self._send("Broken video", "<p>The player will not load.</p>")
		self.assertEqual(sent["recipients"], [CONTACT_ADDRESS])
