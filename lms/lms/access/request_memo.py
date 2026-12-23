import copy
import functools
from collections.abc import Callable
from typing import Any, ParamSpec, TypeVar

import frappe

P = ParamSpec("P")
R = TypeVar("R")

MEMO_KEY = "lms_request_memo"


def memoize_for_request(func: Callable[P, R]) -> Callable[P, R]:
	"""Answer each call once per session user, student view and arguments, until the
	database changes.

	The memo lives in `frappe.db.value_cache`, which each request gets new and Frappe
	empties on every commit and rollback; a write in between drops it too, so an answer
	never outlives a change. Callers get a deep copy, so changing it leaves the memo alone."""

	@functools.wraps(func)
	def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
		memo = get_memo()
		try:
			key = (func, frappe.session.user, student_view_key(), args, frozenset(kwargs.items()))
			hash(key)
		except TypeError:
			return func(*args, **kwargs)
		if key not in memo:
			memo[key] = func(*args, **kwargs)
		return copy.deepcopy(memo[key])

	return wrapper


def get_memo() -> dict[object, Any]:
	"""This transaction's memo, emptied when a write has run since it was filled."""
	memo = frappe.db.value_cache[MEMO_KEY]
	if memo.get("writes") != frappe.db.transaction_writes:
		memo.clear()
		memo["writes"] = frappe.db.transaction_writes
	return memo


def student_view_key() -> tuple[str, frozenset[tuple[str, str]], bool] | None:
	view = frappe.flags.student_view
	if not view:
		return None
	return (view.user, frozenset(view.targets), view.enrolled)
