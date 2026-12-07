from lms.lms.ai import characters
from lms.lms.test_helpers import BaseTestUtils


class TestCastNames(BaseTestUtils):
	"""A role-play partner always has a name on screen, whichever path wrote the plan."""

	def test_name_cast_fills_the_name_from_the_cast_and_keeps_a_given_one(self):
		self.assertEqual(characters.name_cast({"cast": "quilla"})["character"], "Quilla")
		self.assertEqual(characters.name_cast({"cast": "quilla", "character": "Q"})["character"], "Q")
		self.assertNotIn("character", characters.name_cast({"cast": "nobody"}))
		self.assertNotIn("character", characters.name_cast({}))
