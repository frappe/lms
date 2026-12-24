import json
from unittest.mock import patch

import frappe
import frappe.client
from frappe.utils import escape_html, now_datetime

from lms.lms.access.lesson import resolve_lesson_course
from lms.lms.catalog.batches import get_batches
from lms.lms.catalog.course import delete_course, get_course_details
from lms.lms.catalog.courses import get_courses
from lms.lms.doctype.course_chapter.course_chapter import get_course_outline
from lms.lms.lessons.editing import (
	create_lesson,
	delete_chapter,
	delete_lesson,
	update_chapter_index,
	update_lesson_index,
)
from lms.lms.lessons.page import get_lesson, get_lesson_creation_details
from lms.lms.roles import Role
from lms.tests.test_helpers import BaseTestUtils


def editor_content(*blocks):
	return json.dumps({"time": 0, "version": "2.30.0", "blocks": list(blocks)})


def embed(service, url):
	return {"type": "embed", "data": {"service": service, "source": url, "embed": url, "caption": ""}}


class CourseTestCase(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._user("Instructor", Role.INSTRUCTOR)
		cls.other_instructor = cls._user("Other Instructor", Role.INSTRUCTOR)
		cls.moderator = cls._user("Moderator", Role.MODERATOR)
		cls.student = cls._user("Student")


class TestAuthoring(CourseTestCase):
	def setUp(self):
		super().setUp()
		self.course = self._course_with_lessons(self.instructor, lessons=2)
		self.other_course = self._course_with_lessons(self.other_instructor)

	def test_only_the_courses_authors_change_its_outline(self):
		for user, allowed in (
			(self.instructor, True),
			(self.moderator, True),
			(self.other_instructor, False),
		):
			frappe.set_user(user)
			with self.subTest(user=user):
				if allowed:
					self.assertTrue(create_lesson(self.course.chapter, "Added"))
				else:
					with self.assertRaises(frappe.PermissionError):
						create_lesson(self.course.chapter, "Added")
					with self.assertRaises(frappe.PermissionError):
						delete_chapter(self.course.chapter)
					chapter = frappe.get_doc("Course Chapter", self.course.chapter)
					chapter.title = "Taken"
					with self.assertRaises(frappe.PermissionError):
						chapter.save()

	def test_a_lesson_title_is_checked_before_anything_is_inserted(self):
		frappe.set_user(self.instructor)
		lessons = frappe.db.count("Course Lesson")
		for title in ("   ", "x" * 200):
			with self.subTest(title=title), self.assertRaises(frappe.ValidationError):
				create_lesson(self.course.chapter, title)
		self.assertEqual(frappe.db.count("Course Lesson"), lessons)

	def test_a_lesson_moves_only_between_courses_the_mover_authors(self):
		"""B-4: a lesson moved to another course takes its progress with it."""
		lesson = self.course.lessons[0]
		self._create_enrollment(self.student, self.course.name)
		self._create_progress(self.student, self.course.name, lesson)
		frappe.set_user(self.instructor)
		with self.assertRaises(frappe.PermissionError):
			update_lesson_index(lesson, self.course.chapter, self.other_course.chapter, 0)
		self.assertEqual(frappe.db.get_value("Course Lesson", lesson, "course"), self.course.name)

		frappe.set_user(self.moderator)
		update_lesson_index(lesson, self.course.chapter, self.other_course.chapter, 0)
		self.assertEqual(
			frappe.db.get_value("Course Lesson", lesson, ["chapter", "course"]),
			(self.other_course.chapter, self.other_course.name),
		)
		progress = frappe.db.get_value("LMS Course Progress", {"lesson": lesson}, ["chapter", "course"])
		self.assertEqual(progress, (self.other_course.chapter, self.other_course.name))
		delete_chapter(self.course.chapter)

	def test_moving_a_lesson_from_a_chapter_it_is_not_in_is_refused(self):
		frappe.set_user(self.moderator)
		with self.assertRaisesRegex(frappe.ValidationError, "is not in chapter"):
			update_lesson_index(self.course.lessons[0], self.other_course.chapter, self.course.chapter, 0)

	def test_moving_a_chapter_the_course_does_not_hold_is_refused(self):
		frappe.set_user(self.instructor)
		with self.assertRaisesRegex(frappe.ValidationError, "is not in course"):
			update_chapter_index(self.other_course.chapter, self.course.name, 0)
		self.assertEqual(
			frappe.get_all("Chapter Reference", {"parent": self.course.name}, pluck="chapter"),
			[self.course.chapter],
		)

	def test_an_outline_takes_no_chapter_or_lesson_of_another_course(self):
		"""An outline row of one's own used to open the other author's lesson, and move it here."""
		foreign = self.other_course.lesson
		frappe.set_user(self.instructor)
		chapter = frappe.get_doc("Course Chapter", self.course.chapter)
		chapter.append("lessons", {"lesson": foreign})
		course = frappe.get_doc("LMS Course", self.course.name)
		course.append("chapters", {"chapter": self.other_course.chapter})
		row = frappe.new_doc("Lesson Reference", parent=chapter.name, parenttype="Course Chapter")
		row.update({"parentfield": "lessons", "lesson": foreign})
		for doc in (chapter, course, row):
			with self.subTest(doctype=doc.doctype), self.assertRaises(frappe.PermissionError):
				doc.save()

		# A row from before the check, filed straight into the table.
		frappe.db.set_value("Lesson Reference", {"lesson": self.course.lesson}, "lesson", foreign)
		with self.assertRaises(frappe.PermissionError):
			get_lesson_creation_details(self.course.name, 1, 1)
		with self.assertRaises(frappe.PermissionError):
			update_lesson_index(foreign, self.course.chapter, self.course.chapter, 0)

	def test_the_lesson_editor_follows_the_lesson_docperm(self):
		frappe.set_user(self.instructor)
		self.assertTrue(get_lesson_creation_details(self.course.name, 1, 1)["lesson"])
		with patch("frappe.permissions.has_permission", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				get_lesson_creation_details(self.course.name, 1, 1)

	def test_a_lessons_course_follows_its_chapter_not_the_stored_mirror(self):
		"""B-5: gates read the chapter's course, since `Course Lesson.course` goes stale."""
		lesson = self.course.lessons[0]
		frappe.db.set_value("Course Chapter", self.course.chapter, "course", self.other_course.name)
		self.assertEqual(frappe.db.get_value("Course Lesson", lesson, "course"), self.course.name)
		self.assertEqual(resolve_lesson_course(lesson), self.other_course.name)

	def test_the_lesson_count_follows_the_outline_at_once(self):
		"""B-19: the hourly job used to be the only writer of the count."""
		frappe.set_user(self.instructor)
		create_lesson(self.course.chapter, "Third")
		self.assertEqual(frappe.db.get_value("LMS Course", self.course.name, "lessons"), 3)
		delete_lesson(self.course.lessons[0], self.course.chapter)
		self.assertEqual(get_course_details(self.course.name).lessons, 2)

	def test_an_author_cannot_set_the_fields_the_server_computes(self):
		"""B-18."""
		status = frappe.db.get_value("LMS Course", self.course.name, "status")
		frappe.set_user(self.instructor)
		course = frappe.get_doc("LMS Course", self.course.name)
		course.update(
			{"enrollments": 999, "lessons": 99, "rating": "1", "featured": 1, "status": "Under Review"}
		)
		course.save()
		stored = frappe.db.get_value(
			"LMS Course", course.name, ["enrollments", "lessons", "featured", "status"], as_dict=True
		)
		self.assertEqual(stored, {"enrollments": 0, "lessons": 2, "featured": 0, "status": status})


class TestPublishAndPrice(CourseTestCase):
	"""Only a Moderator publishes or prices a course or batch, even its own instructor, even over REST."""

	def setUp(self):
		super().setUp()
		self.course = self._create_course(f"Priced {frappe.generate_hash(length=6)}", self.instructor).name
		frappe.db.set_value("LMS Course", self.course, "published", 0)
		self.batch = self._create_batch(
			self.course, self.instructor, f"Priced {frappe.generate_hash(length=6)}", evaluator=None
		).name
		frappe.db.set_value("LMS Batch", self.batch, "published", 0)

	def test_an_instructor_cannot_publish_or_price(self):
		frappe.set_user(self.instructor)
		for doctype, name, values in (
			("LMS Course", self.course, {"published": 1}),
			("LMS Course", self.course, {"paid_course": 1}),
			("LMS Course", self.course, {"course_price": 100}),
			("LMS Course", self.course, {"paid_certificate": 1}),
			("LMS Batch", self.batch, {"published": 1}),
			("LMS Batch", self.batch, {"amount": 50}),
		):
			with self.subTest(doctype=doctype, values=values), self.assertRaises(frappe.PermissionError):
				frappe.client.set_value(doctype, name, values)
		frappe.client.set_value("LMS Course", self.course, "short_introduction", "Still editable")

	def test_a_new_course_keeps_the_editors_it_was_given(self):
		editor = self._user("Chosen Editor", Role.INSTRUCTOR)
		course = frappe.new_doc("LMS Course")
		course.update({"title": "Chosen", "short_introduction": "x", "description": "x"})
		course.append("people", {"member": editor, "role": "Editor"})
		course.insert()
		self.assertEqual([row.member for row in course.people], [editor])

	def test_a_new_course_cannot_start_published(self):
		frappe.set_user(self.instructor)
		course = frappe.get_doc(
			{
				"doctype": "LMS Course",
				"title": f"Born Published {frappe.generate_hash(length=6)}",
				"short_introduction": "x",
				"description": "x",
				"published": 1,
				"instructors": [{"instructor": self.instructor}],
			}
		)
		with self.assertRaises(frappe.PermissionError):
			course.insert()

	def test_an_instructor_cannot_make_a_paid_certificate_free(self):
		frappe.db.set_value(
			"LMS Course",
			self.course,
			{"enable_certification": 1, "paid_certificate": 1, "course_price": 100, "currency": "INR"},
		)
		frappe.set_user(self.instructor)
		for values in ({"enable_certification": 0}, {"paid_certificate": 0}):
			with self.subTest(values=values), self.assertRaises(frappe.PermissionError):
				frappe.client.set_value("LMS Course", self.course, values)
		frappe.set_user(self.moderator)
		frappe.client.set_value("LMS Course", self.course, {"enable_certification": 0, "paid_certificate": 0})
		frappe.client.set_value("LMS Batch", self.batch, {"published": 1, "amount": 10})
		self.assertEqual(frappe.db.get_value("LMS Batch", self.batch, "published"), 1)


class TestDeleteCourse(CourseTestCase):
	def test_deleting_a_course_keeps_its_certificates(self):
		"""B-17: learners' certificates outlive the course, which they name by title."""
		course = self._course_with_lessons(self.instructor)
		title = frappe.db.get_value("LMS Course", course.name, "title")
		self._create_enrollment(self.student, course.name)
		self._create_progress(self.student, course.name, course.lesson)
		self._add_rating(course.name, self.student, 0.8, "Good")
		certificate = self._create_certificate(course.name, self.student).name
		quiz = self._create_quiz([], f"Drafted {frappe.generate_hash(length=6)}")
		quiz.db_set({"course": course.name, "drafted_for_course": course.name})
		package = frappe.get_doc(
			{"doctype": "LMS SCORM Package", "course": course.name, "status": "Superseded"}
		).insert()
		coupon = frappe.get_doc(
			{
				"doctype": "LMS Coupon",
				"code": frappe.generate_hash(length=8),
				"discount_type": "Percentage",
				"percentage_discount": 10,
				"applicable_items": [
					{"reference_doctype": "LMS Course", "reference_name": course.name},
					{
						"reference_doctype": "LMS Course",
						"reference_name": self._course_with_lessons(self.instructor).name,
					},
				],
			}
		).insert()

		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			delete_course(course.name)
		frappe.set_user(self.moderator)
		delete_course(course.name)

		for doctype in ("LMS Enrollment", "LMS Course Progress", "LMS Course Review", "Course Lesson"):
			with self.subTest(doctype=doctype):
				self.assertFalse(frappe.db.exists(doctype, {"course": course.name}))
		self.assertFalse(frappe.db.exists("LMS SCORM Package", package.name))
		self.assertEqual(frappe.db.count("LMS Coupon Item", {"parent": coupon.name}), 1)
		self.assertEqual(
			frappe.db.get_value("LMS Certificate", certificate, ["course", "course_title"]), (None, title)
		)

	def test_a_refused_delete_keeps_its_evaluation_meetings(self):
		course = self._course_with_lessons(self.instructor)
		event = frappe.get_doc({"doctype": "Event", "subject": "E", "starts_on": now_datetime()}).insert()
		request = frappe.get_doc(
			{
				"doctype": "LMS Certificate Request",
				"name": frappe.generate_hash(length=10),
				"course": course.name,
				"member": self.student,
				"status": "Upcoming",
				"event": event.name,
			}
		)
		request.db_insert()
		cancel = "lms.lms.evaluations.meetings.cancel_google_event"
		with patch(cancel) as cancel_google_event:
			with patch("frappe.model.delete_doc.check_if_doc_is_linked", side_effect=frappe.LinkExistsError):
				with self.assertRaises(frappe.LinkExistsError):
					frappe.db.savepoint("refused")
					delete_course(course.name)
			frappe.db.rollback(save_point="refused")
			cancel_google_event.assert_not_called()
			delete_course(course.name)
			cancel_google_event.assert_called_once()
		self.assertFalse(frappe.db.exists("Event", event.name))


class TestReviews(CourseTestCase):
	def test_a_rating_must_be_between_one_star_and_five(self):
		course = self._course_with_lessons(self.instructor)
		self._create_enrollment(self.student, course.name)
		for rating in (0, -0.2, 1.5, 5):
			with self.subTest(rating=rating), self.assertRaises(frappe.ValidationError):
				self._add_rating(course.name, self.student, rating, "Out of range")
		self.assertEqual(self._add_rating(course.name, self.student, 0.8, "Good").rating, 0.8)

	def test_an_instructor_reads_instructor_notes_only_of_courses_they_author(self):
		course = self._course_with_lessons(self.other_instructor)
		frappe.db.set_value(
			"Course Lesson", course.lesson, {"include_in_preview": 1, "instructor_notes": "Key"}
		)
		self._create_enrollment(self.instructor, course.name)
		frappe.set_user(self.instructor)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.get("Course Lesson", course.lesson)
		self.assertFalse(frappe.get_list("Course Lesson", {"course": course.name}, ["instructor_notes"]))
		self.assertFalse(frappe.get_list("Course Chapter", {"course": course.name}, ["scorm_package_path"]))
		frappe.set_user(self.other_instructor)
		self.assertEqual(frappe.client.get("Course Lesson", course.lesson)["instructor_notes"], "Key")

	def test_an_instructor_cannot_take_over_a_review_by_sending_its_owner(self):
		course = self._course_with_lessons(self.other_instructor)
		self._create_enrollment(self.student, course.name)
		self._create_enrollment(self.instructor, course.name)
		review = self._add_rating(course.name, self.student, 0.8, "Good")
		forged = {**review.as_dict(convert_dates_to_str=True), "owner": self.instructor, "rating": 0.2}
		frappe.set_user(self.instructor)
		with self.assertRaises(frappe.CannotChangeConstantError):
			frappe.client.save(forged)
		frappe.set_user("Administrator")
		self.assertEqual(
			frappe.db.get_value("LMS Course Review", review.name, ["owner", "rating"]), (self.student, 0.8)
		)


class TestCatalog(CourseTestCase):
	"""get_courses and get_batches are guest endpoints that take caller-supplied filters."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.addClassCleanup(frappe.db.set_single_value, "LMS Settings", "allow_guest_access", 0)
		frappe.db.set_single_value("LMS Settings", "allow_guest_access", 1)
		cls.live = cls._course_with_lessons(cls.instructor).name
		cls.draft = cls._course_with_lessons(cls.instructor, published=0).name
		cls.enrolled_draft = cls._course_with_lessons(cls.instructor, published=0).name
		cls._create_enrollment(cls.student, cls.enrolled_draft)
		cls.draft_batch = cls._create_batch(cls.live, cls.instructor, "Draft Batch", evaluator=None).name
		frappe.db.set_value("LMS Batch", cls.draft_batch, "published", 0)

	def test_unpublished_courses_and_batches_reach_only_their_people(self):
		"""F-39: `{"published": 0}` used to list every draft on the site."""
		for user in ("Guest", self.student):
			frappe.set_user(user)
			with self.subTest(user=user):
				filters = {"published": 0, "title": ("like", "Course %")}
				courses = {row.name for row in get_courses(filters=filters, limit_page_length=500)}
				self.assertNotIn(self.draft, courses)
				self.assertEqual(self.enrolled_draft in courses, user == self.student)
				batches = {row.name for row in get_batches(filters={"published": 0}, limit_page_length=500)}
				self.assertNotIn(self.draft_batch, batches)
				self.assertEqual(get_course_outline(self.draft), [])
				self.assertTrue(get_course_outline(self.live))
		frappe.set_user(self.instructor)
		self.assertIn(self.draft, {row.name for row in get_courses(filters={"created": 1})})

	def test_a_draft_lesson_is_described_only_to_its_people(self):
		lesson = get_lesson  # the lesson endpoint answers by course, chapter and lesson number
		frappe.db.set_value("Course Lesson", {"course": self.draft}, "include_in_preview", 1)
		for user, sees in (("Guest", False), (self.other_instructor, False), (self.instructor, True)):
			frappe.set_user(user)
			with self.subTest(user=user):
				self.assertEqual(bool(lesson(self.draft, 1, 1).get("name")), sees)

	def test_the_course_and_lesson_say_whether_the_caller_may_edit_them(self):
		for user, edits in ((self.student, False), (self.other_instructor, False), (self.instructor, True)):
			frappe.set_user(user)
			with self.subTest(user=user):
				self.assertEqual(bool(get_course_details(self.live).get("can_edit")), edits)
				self.assertEqual(bool(get_lesson(self.live, 1, 1).get("can_edit")), edits)

	def test_a_locked_lesson_says_whether_the_course_is_paid(self):
		frappe.db.set_value("Course Lesson", {"course": self.live}, "include_in_preview", 0)
		frappe.db.set_value("LMS Course", self.live, "paid_course", 1)
		frappe.set_user(self.student)
		locked = get_lesson(self.live, 1, 1)
		self.assertEqual((locked.get("no_preview"), locked.get("paid_course")), (1, 1))

	def test_guests_see_nothing_when_guest_access_is_off(self):
		frappe.db.set_single_value("LMS Settings", "allow_guest_access", 0)
		self.addCleanup(frappe.db.set_single_value, "LMS Settings", "allow_guest_access", 1)
		frappe.set_user("Guest")
		self.assertEqual(get_course_outline(self.live), [])


class TestLessonContent(CourseTestCase):
	"""Lesson content is Editor.js JSON rendered as HTML, so the save cleans it."""

	def setUp(self):
		super().setUp()
		self.course = self._course_with_lessons(self.instructor)
		settings = frappe.get_single("LMS Settings")
		settings.set("trusted_embeds", [])
		settings.set("disabled_embed_services", [])
		settings.save()

	def save(self, content, instructor_content=None):
		lesson = frappe.get_doc("Course Lesson", self.course.lesson)
		lesson.content = content
		lesson.instructor_content = instructor_content
		lesson.save()
		return lesson

	def stored(self, field="content"):
		return frappe.db.get_value("Course Lesson", self.course.lesson, field)

	def test_markup_is_cleaned_from_values_and_keys(self):
		self.save(
			editor_content({"type": "paragraph", "data": {"text": "<img src=x onerror=alert(1)><b>ok</b>"}})
		)
		self.assertNotIn("onerror", self.stored())
		self.assertIn("<b>ok</b>", self.stored())
		self.save(json.dumps({"<svg onload=alert(1)>": "x", "blocks": []}))
		self.assertNotIn("onload", self.stored())

	def test_markup_that_is_not_json_is_escaped_once(self):
		markup = "<img src=x onerror=alert(1)>"
		lesson = self.save(markup, markup)
		self.assertEqual([self.stored(), self.stored("instructor_content")], [escape_html(markup)] * 2)
		lesson.reload()
		lesson.save()
		self.assertEqual(self.stored(), escape_html(markup))

	def test_an_embed_with_a_script_url_is_dropped(self):
		good = embed("drive", "https://drive.google.com/file/d/1A2B3C4D5E/view")
		bad = {**good, "data": {**good["data"], "embed": "javascript:alert(document.domain)//x"}}
		self.save(editor_content(bad, good))
		self.assertEqual(json.loads(self.stored())["blocks"], [good])

	def test_only_enabled_or_trusted_embeds_are_saved(self):
		for block in (
			embed("trusted", "https://evil.example/x"),
			embed("mystery", "https://x.com/a"),
			{
				**embed("codepen", "https://codepen.io/u/pen/a"),
				"data": {"service": "codepen", "embed": "https://evil.example/x"},
			},
		):
			with self.subTest(block=block), self.assertRaises(frappe.ValidationError):
				self.save(editor_content(block))
		settings = frappe.get_single("LMS Settings")
		settings.append(
			"trusted_embeds", {"title": "Genially", "url_pattern": "https://view.genial.ly/*", "enabled": 1}
		)
		settings.save()
		self.save(editor_content(embed("trusted", "https://view.genial.ly/abc")))

	def test_an_embed_saved_before_its_service_was_disabled_survives_an_edit(self):
		vimeo = embed("vimeo", "https://vimeo.com/123456789")
		self.save(editor_content(vimeo))
		settings = frappe.get_single("LMS Settings")
		settings.append("disabled_embed_services", {"service": "vimeo"})
		settings.save()
		self.save(editor_content({**vimeo, "data": {**vimeo["data"], "caption": "New"}}))
		self.assertEqual(json.loads(self.stored())["blocks"][0]["data"]["caption"], "New")
		with self.assertRaises(frappe.ValidationError):
			self.save(editor_content(vimeo, embed("vimeo", "https://vimeo.com/987654321")))

	def test_a_lesson_cannot_place_an_assessment_its_editor_cannot_use(self):
		quiz = self._create_quiz(self._create_quiz_questions(), title="Someone Elses Quiz").name
		self._set_authors("LMS Quiz", quiz, [self.other_instructor])
		frappe.set_user(self.instructor)
		with self.assertRaises(frappe.PermissionError):
			self.save(editor_content({"type": "quiz", "data": {"quiz": quiz}}))

	def test_removing_and_deleting_quiz_placements_restamps_the_oldest_remaining_lesson(self):
		quiz = self._create_quiz(self._create_quiz_questions(), title="Placed Quiz").name
		content = editor_content({"type": "quiz", "data": {"quiz": quiz}})
		original = self.save(content)
		other = self._course_with_lessons(self.instructor)
		remaining = frappe.get_doc("Course Lesson", other.lesson)
		remaining.content = content
		remaining.save()
		oldest_course = self._course_with_lessons(self.instructor)
		oldest = frappe.get_doc("Course Lesson", oldest_course.lesson)
		oldest.content = content
		oldest.save()
		frappe.db.set_value("Course Lesson", oldest.name, "creation", "2020-01-01")
		self.assertEqual(frappe.db.get_value("LMS Quiz", quiz, "lesson"), original.name)

		self.save(editor_content())
		self.assertEqual(frappe.db.get_value("LMS Quiz", quiz, "lesson"), oldest.name)

		delete_lesson(oldest.name, oldest_course.chapter)
		self.assertEqual(
			frappe.db.get_value("LMS Quiz", quiz, ["course", "lesson"]), (other.name, remaining.name)
		)
