from venv import create

import frappe

from lms.install import create_moderator_role


def execute() -> None:
	create_moderator_role()
