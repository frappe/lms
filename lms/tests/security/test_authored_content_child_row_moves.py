# Copyright (c) 2026, FOSS United and Contributors
# See license.txt

"""A child row of authored content, saved on its own, answers to the parent that holds it.

frappe.client.save updates a child row through its stored parent: it loads that
parent, asks `write` on the row there, leaves out the fields that place a row
(`parent`, `parenttype`, `parentfield`) and saves the parent. A request that
restates somebody else's row under the caller's own parent is therefore refused when
the caller cannot write the parent that holds the row, and moves nothing when they can.

This is the door where the row is saved on its own. The other door, where the same
row is carried along by a save of another parent and no child save happens at all, is
test_authored_content_parent_save_moves.py. The fixture they share is
lms/tests/authored_content_actors.py.

The sibling suite test_authored_content_child_rows.py covers the insert half, closed
by `create` in NARROWED_PTYPES.
"""

import frappe
import frappe.client

from lms.lms.access.authored import stored_authors
from lms.tests.authored_content_actors import (
	GATE,
	GATED_PARENTS,
	AuthoredContentChildRowActors,
	registered_validate_hooks,
)


class TestAuthoredContentChildRowMoves(AuthoredContentChildRowActors):
	def _move(self, child_doctype, row, destination, parenttype, parentfield, fields, user):
		"""The request for a move, in the shape frappe.client.save posts it: the whole
		row, restated under another parent."""
		stored = frappe.db.get_value(child_doctype, row, ["modified", "creation", "owner"], as_dict=True)
		with self._acting_as(user):
			frappe.client.save(
				{
					"doctype": child_doctype,
					"name": row,
					"parent": destination,
					"parenttype": parenttype,
					"parentfield": parentfield,
					"idx": 1,
					"modified": str(stored.modified),
					"creation": str(stored.creation),
					"owner": stored.owner,
					"docstatus": 0,
					**fields,
				}
			)

	def test_a_bystander_cannot_move_a_child_row_out_of_another_authors_content(self):
		for child_doctype, parenttype, parentfield, fields, source, destination in self._movable_cases():
			with self.subTest(child=child_doctype):
				row = self._seed_row(child_doctype, source, parenttype, parentfield, fields)
				self.assertTrue(
					frappe.has_permission(parenttype, "write", doc=destination, user=self.bystander.name),
					f"{child_doctype}: the bystander cannot write the destination, so a refusal proves nothing",
				)

				with self.assertRaises(frappe.PermissionError):
					self._move(
						child_doctype,
						row,
						destination,
						parenttype,
						parentfield,
						fields,
						self.bystander.name,
					)

				self.assertEqual(
					frappe.db.get_value(child_doctype, row, "parent"),
					source,
					f"{child_doctype}: the row left its parent anyway",
				)

	def test_an_authors_own_row_is_saved_and_stays_with_its_parent(self):
		"""The control. The same request from the row's own author is not refused, and
		the row stays where it is: a save does not move a row for anybody."""
		for child_doctype, parenttype, parentfield, fields, source, _ in self._movable_cases():
			with self.subTest(child=child_doctype):
				destination = self._content(parenttype, self.author.name, "Own")
				row = self._seed_row(child_doctype, source, parenttype, parentfield, fields)

				self._move(child_doctype, row, destination, parenttype, parentfield, fields, self.author.name)

				self.assertEqual(frappe.db.get_value(child_doctype, row, "parent"), source)

	def test_a_moderator_still_changes_a_child_row_of_content_they_did_not_author(self):
		"""The readmission control: a gate that refuses everyone is not this gate.

		The new marks show the save went through. The row stays where it is.
		"""
		child_doctype, parenttype, parentfield, fields, source, destination = self._movable_cases()[0]
		row = self._seed_row(child_doctype, source, parenttype, parentfield, fields)
		changed = {**fields, "marks": 2}

		self._move(child_doctype, row, destination, parenttype, parentfield, changed, self.moderator.name)

		self.assertEqual(frappe.db.get_value(child_doctype, row, ["parent", "marks"]), (source, 2))

	def test_a_bystander_cannot_strip_the_authors_row_that_locks_them_out(self):
		"""The one case where the move is a privilege change and not only an integrity one.

		is_content_author falls back to `owner` when `authors` is empty, so on content
		that was handed over — inserted by one person and authored by another — taking
		the last `authors` row out hands write back to the inserter. The same request
		from Administrator is accepted and still leaves the row in place. The last part
		removes the row to show that it is what holds the inserter out, rather than
		asserting it.
		"""
		quiz = self._quiz(self.bystander.name, "Handed Over Quiz")
		destination = self._quiz(self.bystander.name, "Bystander Own Quiz")
		frappe.db.delete("LMS Content Author", {"parent": quiz, "parentfield": "authors"})
		row = self._seed_row("LMS Content Author", quiz, "LMS Quiz", "authors", {"author": self.author.name})
		self.assertEqual(stored_authors("LMS Quiz", quiz), [self.author.name])
		self.assertFalse(frappe.has_permission("LMS Quiz", "write", doc=quiz, user=self.bystander.name))

		with self.assertRaises(frappe.PermissionError):
			self._move(
				"LMS Content Author",
				row,
				destination,
				"LMS Quiz",
				"authors",
				{"author": self.author.name},
				self.bystander.name,
			)

		self.assertEqual(stored_authors("LMS Quiz", quiz), [self.author.name])
		self.assertFalse(frappe.has_permission("LMS Quiz", "write", doc=quiz, user=self.bystander.name))
		self._move(
			"LMS Content Author",
			row,
			destination,
			"LMS Quiz",
			"authors",
			{"author": self.author.name},
			"Administrator",
		)
		self.assertEqual(stored_authors("LMS Quiz", quiz), [self.author.name])
		self.assertFalse(frappe.has_permission("LMS Quiz", "write", doc=quiz, user=self.bystander.name))

		frappe.db.delete("LMS Content Author", {"name": row})
		self.assertEqual(stored_authors("LMS Quiz", quiz), [])
		self.assertTrue(
			frappe.has_permission("LMS Quiz", "write", doc=quiz, user=self.bystander.name),
			"the stripped row was not what was holding the bystander out",
		)

	def test_a_row_whose_stored_parent_is_gone_is_not_saved(self):
		"""An orphan row is saved by nobody, Administrator included.

		A child row is saved through its stored parent, so a row whose parent has been
		deleted is reported missing before any permission is asked. Orphan rows in that
		state exist wherever an exercise was destroyed by a bulk `frappe.db.delete`,
		which left its `LMS Test Case` rows standing. One costs nothing this app can
		reach: it is loaded by no parent and can only arrive in a hand-written payload.
		"""
		fields = {"input": "3 4", "expected_output": "7"}
		source = self._exercise(self.author.name, "Deleted Source Exercise")
		row = self._seed_row("LMS Test Case", source, "LMS Programming Exercise", "test_cases", fields)
		destination = self._exercise(self.bystander.name, "Orphan Destination Exercise")
		frappe.db.delete("LMS Programming Exercise", {"name": source})
		self.assertFalse(frappe.db.exists("LMS Programming Exercise", source))

		for user in (self.bystander.name, "Administrator"):
			with self.subTest(user=user):
				with self.assertRaises(frappe.DoesNotExistError):
					self._move(
						"LMS Test Case",
						row,
						destination,
						"LMS Programming Exercise",
						"test_cases",
						fields,
						user,
					)
				self.assertEqual(frappe.db.get_value("LMS Test Case", row, "parent"), source)

	def test_every_child_table_the_authored_doctypes_carry_is_registered(self):
		"""The coverage pin, read off the parents rather than off a list.

		A child table added to one of these doctypes later would be gated by nothing and
		no test above would notice, so the registration is compared against the meta.
		"""
		for parent in GATED_PARENTS:
			for field in frappe.get_meta(parent).get_table_fields():
				with self.subTest(parent=parent, parentfield=field.fieldname):
					self.assertIn(GATE, registered_validate_hooks(field.options))
