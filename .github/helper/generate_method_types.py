"""Write frontend/src/data/methods.d.ts from the type hints of every whitelisted function in lms/.

Reads the source with `ast`, so it needs no site. A hint it cannot map becomes `unknown`.
Run from the app root: `python .github/helper/generate_method_types.py [--check]`.
"""

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "frontend/src/data/methods.d.ts"
SCALARS = {
	"str": "string",
	"int": "number",
	"float": "number",
	"bool": "boolean | 0 | 1",
	"None": "null",
	"Any": "any",
	"dict": "Record<string, any>",
	"list": "any[]",
	"tuple": "any[]",
	"frappe._dict": "Record<string, any>",
}


class Module:
	"""One parsed lms module and the names it defines or imports from other lms modules."""

	cache: dict[str, "Module | None"] = {}

	def __init__(self, path: Path):
		self.tree = ast.parse(path.read_text())
		self.classes = {n.name: n for n in self.tree.body if isinstance(n, ast.ClassDef)}
		self.aliases = {
			n.targets[0].id: n.value
			for n in self.tree.body
			if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
		}
		self.imports = {
			alias.asname or alias.name: node.module
			for node in self.tree.body
			if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("lms")
			for alias in node.names
		}

	@classmethod
	def load(cls, dotted: str) -> "Module | None":
		if dotted not in cls.cache:
			base = ROOT / dotted.replace(".", "/")
			path = next((p for p in (base.with_suffix(".py"), base / "__init__.py") if p.exists()), None)
			cls.cache[dotted] = cls(path) if path else None
		return cls.cache[dotted]

	def resolve(self, name: str) -> tuple["Module", ast.AST] | None:
		if name in self.classes:
			return self, self.classes[name]
		if name in self.aliases:
			return self, self.aliases[name]
		other = Module.load(self.imports[name]) if name in self.imports else None
		return other.resolve(name) if other else None

	def to_ts(self, node: ast.AST | None) -> str:
		if node is None:
			return "unknown"
		text = ast.unparse(node)
		if text in SCALARS:
			return SCALARS[text]
		if isinstance(node, ast.Constant):
			return "null" if node.value is None else repr(node.value)
		if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
			return f"{self.to_ts(node.left)} | {self.to_ts(node.right)}"
		if isinstance(node, ast.Subscript):
			return self.generic_to_ts(ast.unparse(node.value), node.slice)
		if isinstance(node, ast.Name) and (found := self.resolve(node.id)):
			module, target = found
			return (
				module.typed_dict_to_ts(target) if isinstance(target, ast.ClassDef) else module.to_ts(target)
			)
		return "unknown"

	def generic_to_ts(self, name: str, arguments: ast.AST) -> str:
		items = arguments.elts if isinstance(arguments, ast.Tuple) else [arguments]
		types = [self.to_ts(item) for item in items]
		if name == "list":
			return f"Array<{types[0]}>"
		if name == "dict":
			return f"Record<string, {types[1]}>"
		if name == "tuple":
			return f"[{', '.join(types)}]"
		if name in ("Literal", "Union"):
			return " | ".join(types)
		if name == "Optional":
			return f"{types[0]} | null"
		return "unknown"

	def typed_dict_to_ts(self, node: ast.ClassDef) -> str:
		if not any(ast.unparse(base) == "TypedDict" for base in node.bases):
			return "unknown"
		total = all(not (k.arg == "total" and ast.unparse(k.value) == "False") for k in node.keywords)
		fields = []
		for field in node.body:
			if not (isinstance(field, ast.AnnAssign) and isinstance(field.target, ast.Name)):
				continue
			annotation = field.annotation
			optional = not total
			if isinstance(annotation, ast.Subscript) and ast.unparse(annotation.value) == "NotRequired":
				annotation, optional = annotation.slice, True
			fields.append(f"{field.target.id}{'?' if optional else ''}: {self.to_ts(annotation)}")
		return "{ " + "; ".join(fields) + " }" if fields else "{}"

	def params_to_ts(self, function: ast.FunctionDef) -> str:
		arguments = function.args
		positional = arguments.args
		defaults = [None] * (len(positional) - len(arguments.defaults)) + arguments.defaults
		pairs = [
			*zip(positional, defaults, strict=True),
			*zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True),
		]
		fields = [
			f"{argument.arg}{'' if default is None else '?'}: {self.to_ts(argument.annotation)}"
			for argument, default in pairs
		]
		if arguments.kwarg:
			fields.append("[key: string]: any")
		return "{ " + "; ".join(fields) + " }" if fields else "{}"


def is_whitelisted(function: ast.FunctionDef) -> bool:
	return any("whitelist" in ast.unparse(decorator) for decorator in function.decorator_list)


def method_entries() -> list[str]:
	entries = []
	for path in sorted((ROOT / "lms").rglob("*.py")):
		if "test" in path.name:
			continue
		dotted = ".".join(path.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__")
		module = Module.load(dotted)
		for node in module.tree.body:
			if isinstance(node, ast.FunctionDef) and is_whitelisted(node):
				params, result = module.params_to_ts(node), module.to_ts(node.returns)
				entries.append(f"\t\t'{dotted}.{node.name}': {{ params: {params}; result: {result} }}")
	return entries


def render() -> str:
	body = "\n".join(method_entries())
	return (
		"// Generated by .github/helper/generate_method_types.py from the server's type hints. Do not edit.\n"
		"export {}\n\n"
		"declare module './sdk/types' {\n"
		"\tinterface FrappeMethods {\n"
		f"{body}\n"
		"\t}\n"
		"}\n"
	)


if __name__ == "__main__":
	text = render()
	if "--check" in sys.argv:
		sys.exit(0 if OUTPUT.exists() and OUTPUT.read_text() == text else "methods.d.ts is stale")
	OUTPUT.write_text(text)
