"""Fail when LMS code gets worse than .github/quality-baseline.json, and when the baseline is stale.

Checks (app code only: no tests, patches or test_*.py):
  complexity        a function's cyclomatic complexity is above 8 (ruff C901)
  length            a Python file is longer than 700 lines
  whitelist-doc     a whitelisted function has no docstring
  whitelist-methods a whitelisted function does not set methods=
  guest-rate-limit  an allow_guest function has no @rate_limit
  import-cycle      a module is in a cycle of module-level imports, so the app cannot load
  hook-path         a path in hooks.py or patches.txt names no function, so its event fails when it fires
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
import re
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


def module_name(path: Path) -> str:
	return ".".join(path.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__")


def module_level_imports(tree: ast.Module, modules: set[str]) -> set[str]:
	"""The app modules a file imports when it loads: not inside a function or `if TYPE_CHECKING`."""
	found, pending = set(), list(tree.body)
	while pending:
		node = pending.pop()
		if isinstance(node, ast.Import):
			found |= {alias.name for alias in node.names}
		elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
			found |= {node.module, *(f"{node.module}.{alias.name}" for alias in node.names)}
		elif isinstance(node, ast.If | ast.Try | ast.With) and "TYPE_CHECKING" not in ast.dump(node):
			pending += ast.iter_child_nodes(node)
	return found & modules


def import_cycle_violations(files: list[Path]) -> Counter:
	trees = {module_name(path): ast.parse(path.read_text()) for path in files}
	imports = {name: module_level_imports(tree, set(trees)) - {name} for name, tree in trees.items()}

	def reaches(start: str, target: str) -> bool:
		seen, pending = set(), [start]
		while pending:
			name = pending.pop()
			if name == target:
				return True
			if name not in seen:
				seen.add(name)
				pending += imports[name]
		return False

	return Counter(
		f"import-cycle:{name}" for name in trees if any(reaches(other, name) for other in imports[name])
	)


def defines(path: str) -> bool:
	"""Whether `lms.a.b.name` is a module, or a name its module binds at the top."""
	parts = path.split(".")
	for cut in (len(parts), len(parts) - 1):
		base = ROOT.joinpath(*parts[:cut])
		file = next((f for f in (base.with_suffix(".py"), base / "__init__.py") if f.exists()), None)
		if file and cut == len(parts):
			return True
		if file:
			bound = set()
			for node in ast.parse(file.read_text()).body:
				bound |= {getattr(node, "name", None)}
				bound |= {
					target.id for target in getattr(node, "targets", []) if isinstance(target, ast.Name)
				}
				bound |= {alias.asname or alias.name for alias in getattr(node, "names", [])}
			return parts[-1] in bound
	return False


def hook_path_violations() -> Counter:
	hooks = ast.walk(ast.parse((ROOT / "lms" / "hooks.py").read_text()))
	paths = {node.value for node in hooks if isinstance(node, ast.Constant) and isinstance(node.value, str)}
	patches = (ROOT / "lms" / "patches.txt").read_text().splitlines()
	paths |= {f"{line.split()[0]}.execute" for line in patches if line.startswith("lms.")}
	named = {
		path for path in paths if re.fullmatch(r"lms(\.\w+)+", path) and not path.endswith((".js", ".css"))
	}
	return Counter(f"hook-path:{path}" for path in named if not defines(path))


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
		current += import_cycle_violations(files) + hook_path_violations()
		prefixes += ("complexity:", "length:", "whitelist-", "guest-", "import-cycle:", "hook-path:")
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
