"""Fail when LMS code gets worse than .github/quality-baseline.json, and when the baseline is stale.

Checks (app code only: no tests, patches or test_*.py):
  complexity        a function's cyclomatic complexity is above 8 (ruff C901)
  length            a Python file is longer than 700 lines
  whitelist-doc     a whitelisted function has no docstring
  whitelist-methods a whitelisted function does not set methods=
  guest-rate-limit  an allow_guest function has no @rate_limit
  types:<rule>      basedpyright errors per file and rule (only with --types)

The baseline may only shrink. A new violation fails the run; so does a fixed
one, until `--update` rewrites the baseline, so every PR that fixes code also
records it.

Usage:
  python .github/helper/quality_gate.py [--types --python <env python>] [--update]
"""

import argparse
import ast
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / ".github" / "quality-baseline.json"
MAX_COMPLEXITY = 8
MAX_LINES = 700


def app_files() -> list[Path]:
	def is_app_code(path: Path) -> bool:
		parts = path.relative_to(ROOT).parts
		return not ({"tests", "patches", "node_modules", "public"} & set(parts)) and not path.name.startswith(
			"test_"
		)

	return sorted(path for path in (ROOT / "lms").rglob("*.py") if is_app_code(path))


def relative(path: Path | str) -> str:
	return str(Path(path).resolve().relative_to(ROOT))


def complexity_violations(files: list[Path]) -> Counter:
	result = subprocess.run(
		[
			"ruff",
			"check",
			"--select",
			"C901",
			"--config",
			f"lint.mccabe.max-complexity={MAX_COMPLEXITY}",
			"--output-format",
			"json",
			"--exit-zero",
			*[str(file) for file in files],
		],
		capture_output=True,
		text=True,
		check=True,
	)
	found = Counter()
	for item in json.loads(result.stdout):
		function = item["message"].split("`")[1]
		found[f"complexity:{relative(item['filename'])}:{function}"] += 1
	return found


def length_violations(files: list[Path]) -> Counter:
	found = Counter()
	for path in files:
		if len(path.read_text().splitlines()) > MAX_LINES:
			found[f"length:{relative(path)}"] = 1
	return found


def whitelist_violations(files: list[Path]) -> Counter:
	found = Counter()
	for path in files:
		for node in ast.walk(ast.parse(path.read_text())):
			if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
				continue
			decorators = [ast.unparse(decorator) for decorator in node.decorator_list]
			whitelist = next((d for d in decorators if "whitelist" in d), None)
			if whitelist is None:
				continue
			key = f"{relative(path)}:{node.name}"
			if not ast.get_docstring(node):
				found[f"whitelist-doc:{key}"] += 1
			if "methods=" not in whitelist:
				found[f"whitelist-methods:{key}"] += 1
			if "allow_guest=True" in whitelist and not any("rate_limit" in d for d in decorators):
				found[f"guest-rate-limit:{key}"] += 1
	return found


def type_violations(python: str) -> Counter:
	result = subprocess.run(
		["basedpyright", "--pythonpath", python, "--outputjson"],
		cwd=ROOT,
		capture_output=True,
		text=True,
	)
	found = Counter()
	for item in json.loads(result.stdout)["generalDiagnostics"]:
		if item["severity"] == "error":
			found[f"types:{relative(item['file'])}:{item.get('rule', 'error')}"] += 1
	return found


def compare(current: Counter, baseline: dict[str, int], prefixes: tuple[str, ...]) -> list[str]:
	problems = []
	for key in sorted(set(current) | set(baseline)):
		if not key.startswith(prefixes):
			continue
		now, before = current.get(key, 0), baseline.get(key, 0)
		if now > before:
			problems.append(f"new: {key} ({before} -> {now})")
		elif now < before:
			problems.append(f"fixed, update the baseline: {key} ({before} -> {now})")
	return problems


def main() -> int:
	parser = argparse.ArgumentParser()
	parser.add_argument("--types", action="store_true", help="also run basedpyright")
	parser.add_argument("--types-only", action="store_true", help="run only basedpyright")
	parser.add_argument("--python", default=sys.executable, help="interpreter with frappe installed")
	parser.add_argument("--update", action="store_true", help="rewrite the baseline")
	args = parser.parse_args()

	files = app_files()
	current = Counter()
	prefixes: tuple[str, ...] = ()
	if not args.types_only:
		current += complexity_violations(files) + length_violations(files) + whitelist_violations(files)
		prefixes += ("complexity:", "length:", "whitelist-", "guest-")
	if args.types or args.types_only:
		current += type_violations(args.python)
		prefixes += ("types:",)

	baseline = json.loads(BASELINE.read_text()) if BASELINE.exists() else {}
	if args.update:
		kept = {key: count for key, count in baseline.items() if not key.startswith(prefixes)}
		BASELINE.write_text(json.dumps(dict(sorted({**kept, **current}.items())), indent=1) + "\n")
		print(f"baseline written: {sum(current.values())} violations")
		return 0

	problems = compare(current, baseline, prefixes)
	for problem in problems:
		print(problem)
	if problems:
		print("\nFix the new ones. For fixed ones run: python .github/helper/quality_gate.py --update")
		return 1
	print(f"quality gate passed ({sum(current.values())} known violations left)")
	return 0


if __name__ == "__main__":
	sys.exit(main())
