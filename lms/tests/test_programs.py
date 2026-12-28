from unittest.mock import patch

import frappe

from lms.command_palette import get_permitted_names
from lms.lms.doctype.lms_program.lms_program import (
	enroll_in_program,
	get_program_details,
	get_program_list,
	get_programs,
)
from lms.lms.enrollments.courses import enroll_in_course
from lms.lms.payments.checkout import Checkout
from lms.lms.program_progress import recount_program_progress, recount_progress
from lms.tests.test_helpers import BaseTestUtils


class TestProgramGuards(BaseTestUtils):
	"""Program rules a learner could step around, with users whose email is not their ID."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		suffix = frappe.generate_hash(length=6)
		cls.instructor = cls._create_user_with_other_email("Program Instructor", ["LMS Instructor"]).name
		cls.learner = cls._create_user_with_other_email("Program Learner", ["LMS Student"]).name
		cls.other = cls._create_user_with_other_email("Program Other", ["LMS Student"]).name
		cls._require_no_moderators(cls.instructor, cls.learner, cls.other)
		cls.first = cls._create_course(title=f"Program First {suffix}", instructor=cls.instructor).name
		cls.second = cls._create_course(title=f"Program Second {suffix}", instructor=cls.instructor).name

	def new_program(self, **fields):
		courses = [{"course": self.first}, {"course": self.second}]
		return frappe.get_doc(
			{
				"doctype": "LMS Program",
				"title": f"Guard Program {frappe.generate_hash(length=6)}",
				"published": 1,
				"program_courses": courses,
				**fields,
			}
		).insert()

	def set_progress(self, course, progress):
		enrollment = self._create_enrollment(self.learner, course)
		frappe.db.set_value("LMS Enrollment", enrollment.name, "progress", progress)

	def as_learner(self, method, *args):
		frappe.set_user(self.learner)
		try:
			return method(*args)
		finally:
			frappe.set_user("Administrator")

	def test_a_learner_cannot_enroll_someone_else(self):
		program = self.new_program()
		frappe.set_user(self.learner)

		with self.assertRaises(frappe.PermissionError):
			program.enroll_member(self.other)

	def test_a_learner_cannot_join_an_unpublished_program(self):
		program = self.new_program(published=0)

		with self.assertRaisesRegex(frappe.ValidationError, "unpublished"):
			self.as_learner(enroll_in_program, program.name)

	def test_joining_counts_the_courses_already_done(self):
		# B-13: the member row started at 0 until the next course write.
		self.set_progress(self.first, 100)
		self.set_progress(self.second, 50)
		program = self.new_program()

		self.as_learner(enroll_in_program, program.name)

		progress = frappe.db.get_value("LMS Program Member", {"parent": program.name}, "progress")
		self.assertEqual(progress, 75)

	def test_the_recount_reads_the_stored_course_progress(self):
		# B-13: each request averaged its own snapshot; the queued recount reads after commit.
		program = self.new_program(program_members=[{"member": self.learner}])
		with patch("frappe.enqueue") as enqueue:
			self.set_progress(self.first, 100)
		self.assertEqual(enqueue.call_args.kwargs, {"member": self.learner, "enqueue_after_commit": True})

		recount_progress(self.learner)

		progress = frappe.db.get_value("LMS Program Member", {"parent": program.name}, "progress")
		self.assertEqual(progress, 50)

	def test_adding_a_course_recounts_the_members(self):
		# B-13: the member row kept the average over the old courses.
		program = self.new_program(program_courses=[{"course": self.first}])
		self.set_progress(self.first, 100)
		program.append("program_members", {"member": self.learner})
		program.save()
		recount_program_progress(program.name)
		self.assertEqual(frappe.db.get_value("LMS Program Member", {"parent": program.name}, "progress"), 100)

		program.append("program_courses", {"course": self.second})
		with patch("frappe.enqueue") as enqueue:
			program.save()
		self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
		recount_program_progress(enqueue.call_args.kwargs["program"])

		progress = frappe.db.get_value("LMS Program Member", {"parent": program.name}, "progress")
		self.assertEqual(progress, 50)

	def test_deleting_a_course_recounts_the_members(self):
		third = self._create_course(
			title=f"Program Third {frappe.generate_hash(length=6)}", instructor=self.instructor
		).name
		program = self.new_program(
			program_courses=[{"course": self.first}, {"course": third}],
			program_members=[{"member": self.learner}],
		)
		self.set_progress(self.first, 100)

		with patch("frappe.enqueue") as enqueue:
			frappe.delete_doc("LMS Course", third)
		recounts = [c.kwargs for c in enqueue.call_args_list if c.args == (recount_program_progress,)]
		self.assertEqual(recounts[0]["program"], program.name)
		recount_program_progress(program.name)

		progress = frappe.db.get_value("LMS Program Member", {"parent": program.name}, "progress")
		self.assertEqual(progress, 100)

	def test_an_instructor_orders_only_their_own_courses(self):
		other = self._create_user_with_other_email("Program Stranger", ["LMS Instructor"]).name
		frappe.set_user(other)
		with self.assertRaises(frappe.PermissionError):
			self.new_program(enforce_course_order=1)
		program = self.new_program()
		program.enforce_course_order = 1
		with self.assertRaises(frappe.PermissionError):
			program.save()
		frappe.set_user("Administrator")
		frappe.db.set_value("LMS Course", self.first, "published", 0)
		frappe.set_user(other)
		with self.assertRaises(frappe.PermissionError):
			self.new_program()
		frappe.set_user(self.instructor)
		self.assertTrue(self.new_program(enforce_course_order=1).name)

	def test_course_order_holds_on_the_server(self):
		# B-12: the order was only a greyed-out card.
		self.new_program(enforce_course_order=1, program_members=[{"member": self.learner}])

		with self.assertRaisesRegex(frappe.PermissionError, "previous course"):
			self.as_learner(enroll_in_course, self.second)

		self.set_progress(self.first, 100)
		self.assertTrue(self.as_learner(enroll_in_course, self.second))

	def test_course_order_holds_for_a_certificate_checkout(self):
		self.new_program(enforce_course_order=1, program_members=[{"member": self.learner}])
		frappe.db.set_value(
			"LMS Course", self.second, {"published": 1, "paid_course": 0, "paid_certificate": 1}
		)

		with self.assertRaisesRegex(frappe.PermissionError, "previous course"):
			self.as_learner(Checkout("certificate", self.second).check_for_sale)

		self.set_progress(self.first, 100)
		self.as_learner(Checkout("certificate", self.second).check_for_sale)

	def test_a_hidden_course_is_left_out_of_the_program_page(self):
		# B-11: build_course_details returned {} and the page raised AttributeError.
		program = self.new_program(program_members=[{"member": self.learner}])
		frappe.db.set_value("LMS Course", self.first, "published", 0)

		details = self.as_learner(get_program_details, program.name)

		self.assertEqual([(c.name, c.eligible) for c in details["courses"]], [(self.second, False)])

	def test_a_learner_lists_their_programs_and_the_published_ones(self):
		mine = self.new_program(published=0, program_members=[{"member": self.learner}])
		published = self.new_program()
		hidden = self.new_program(published=0)

		programs = self.as_learner(get_programs)

		enrolled = {p["name"]: p["progress"] for p in programs["enrolled"]}
		listed = {p["name"] for p in programs["published"]}
		self.assertEqual(enrolled.get(mine.name), 0)
		self.assertIn(published.name, listed)
		self.assertNotIn(hidden.name, enrolled.keys() | listed)

	def test_joining_twice_keeps_one_member_row(self):
		program = self.new_program()
		for _ in range(2):
			self.as_learner(enroll_in_program, program.name)
		self.assertEqual(frappe.db.count("LMS Program Member", {"parent": program.name}), 1)
		program.reload()
		program.append("program_members", {"member": self.learner})
		with self.assertRaises(frappe.ValidationError):
			program.save()

	def test_learners_tell_membership_from_the_program_page_not_rest(self):
		program = self.new_program(program_members=[{"member": self.learner}])
		for user, member in ((self.learner, True), (self.other, False)):
			frappe.set_user(user)
			with self.subTest(user=user):
				self.assertIs(get_program_details(program.name)["is_member"], member)
				with self.assertRaises(frappe.PermissionError):
					frappe.get_list("LMS Program", fields=["program_members.member"])

	def test_only_a_programs_authors_and_moderators_change_it(self):
		program = self.new_program().name
		self._set_authors("LMS Program", program, [self.instructor])
		other_author = self._user("Other Author", "LMS Instructor")
		moderator = self._user("Moderator", "Moderator")
		for user, allowed in ((self.instructor, True), (moderator, True), (other_author, False)):
			with self.subTest(user=user):
				for ptype in ("write", "delete"):
					self.assertEqual(
						frappe.has_permission("LMS Program", ptype, doc=program, user=user), allowed
					)

	def test_staff_read_the_members_only_of_programs_they_author(self):
		program = self.new_program(program_members=[{"member": self.learner}]).name
		self._set_authors("LMS Program", program, [self.instructor])
		other_author = self._user("Other Author", "LMS Instructor")
		evaluator = self._user("Evaluator", "LMS Evaluator")
		for user, allowed in ((self.instructor, True), (other_author, False), (evaluator, False)):
			frappe.set_user(user)
			with self.subTest(user=user):
				self.assertEqual(frappe.has_permission("LMS Program", "read", doc=program), allowed)
				members = frappe.get_list("LMS Program", {"name": program}, ["program_members.progress"])
				self.assertEqual(bool(members), allowed)
				# The page, which names no member, stays open to them.
				self.assertEqual(get_program_details(program)["name"], program)
				self.assertIn(program, [row["name"] for row in get_programs()["published"]])
				found = get_permitted_names([{"doctype": "LMS Program", "name": program}])
				self.assertEqual(found, {"LMS Program": {program}})

	def test_an_author_lists_every_published_program_and_their_own_drafts(self):
		title = f"Listed {frappe.generate_hash(length=6)}"
		theirs, draft, own_draft = (
			self.new_program(title=f"{title} {i}", published=int(i == 0)).name for i in range(3)
		)
		for program, author in (
			(theirs, "Administrator"),
			(draft, "Administrator"),
			(own_draft, self.instructor),
		):
			self._set_authors("LMS Program", program, [author])
		# A colleague it is shared with to read still only joins it.
		frappe.share.add_docshare("LMS Program", theirs, self.instructor, read=1)
		moderator = self._user("Moderator", "Moderator")
		for user, published, listed in (
			(self.instructor, True, {theirs: False}),
			(self.instructor, False, {own_draft: True}),
			(moderator, True, {theirs: True}),
			(moderator, False, {draft: True, own_draft: True}),
		):
			frappe.set_user(user)
			with self.subTest(user=user, published=published):
				result = get_program_list(published=published, title=title)
				self.assertEqual({row["name"]: row["can_edit"] for row in result["programs"]}, listed)
				self.assertEqual(result["total"], len(listed))
		frappe.set_user(self.learner)
		self.assertRaises(frappe.PermissionError, get_program_list)
