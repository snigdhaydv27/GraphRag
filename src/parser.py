import ast
import re
from pathlib import PurePosixPath

import tree_sitter_python
from tree_sitter import Language, Parser

from .config import LIMIT

LANG = Language(tree_sitter_python.language())


def module(path):
    parts = list(PurePosixPath(path).with_suffix("").parts)
    if parts[0] == "src" and len(parts) > 1:
        parts.pop(0)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts) or "__root__"


def lexical(text):
    words = re.findall(r"\w+", text)
    parts = re.sub(
        r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", text.replace("_", " ")
    )
    return (" ".join(words) + " " + parts).lower()


def chunks(path, source, count, fixed=False):
    lines = source.splitlines(keepends=True)
    mod = module(path)
    cuts = set()
    if path.endswith(".py") and not fixed:
        tree = Parser(LANG).parse(source.encode())
        stack = [tree.root_node]
        while stack:
            node = stack.pop()
            if node.type.endswith(("_statement", "_definition")):
                cuts.add(node.start_point.row + 1)
            stack.extend(node.named_children)

    def split(name, indices, header=""):
        buf = ""
        start = last = 0
        for i in indices:
            line = lines[i - 1]
            if buf and (
                last + 1 != i
                or count(header + buf + line) > LIMIT
                or (i in cuts and count(header + buf) >= LIMIT * 0.78)
            ):
                yield name, start, last, header + buf
                buf = ""
            if not buf:
                start = i
            while count(header + line) > LIMIT:
                lo, hi = 1, len(line)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if count(header + line[:mid]) <= LIMIT:
                        lo = mid
                    else:
                        hi = mid - 1
                yield name, i, i, header + line[:lo]
                line = line[lo:]
            buf += line
            last = i
        if buf.strip():
            yield name, start, last, header + buf

    if fixed:
        for i in range(0, len(source), 500):
            piece = source[i : i + 500]
            start = source.count("\n", 0, i) + 1
            yield mod, start, start + piece.rstrip("\n").count("\n"), piece
        return
    try:
        root = ast.parse(source) if path.endswith(".py") else None
    except (SyntaxError, ValueError):
        root = None

    def walk(node, name, indices):
        rest = set(indices)
        for child in node.body if node else []:
            if not isinstance(
                child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
            ):
                continue
            key = name + "." + child.name
            begin = min([child.lineno] + [d.lineno for d in child.decorator_list])
            region = range(begin, child.end_lineno + 1)
            rest.difference_update(region)
            if isinstance(child, ast.ClassDef):
                yield from walk(child, key, region)
            else:
                header = f"# {name}\n" if isinstance(node, ast.ClassDef) else ""
                yield from split(
                    key, region, header if count(header) < LIMIT // 3 else ""
                )
        yield from split(name, sorted(rest))
        if isinstance(node, ast.ClassDef):
            # Store actual signature spans separately so citations never cover omitted bodies.
            for child in node.body:
                if (
                    isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and child.body[0].lineno > child.lineno
                ):
                    yield from split(name, range(child.lineno, child.body[0].lineno))

    yield from walk(root, mod, range(1, len(lines) + 1))


def references(path, source):
    if not path.endswith(".py"):
        return []
    try:
        root = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    mod = module(path)
    package = mod.split(".") if path.endswith("__init__.py") else mod.split(".")[:-1]
    refs = []

    class Visitor(ast.NodeVisitor):
        scope = mod
        owner = ""
        aliases = {}

        def ref(self, node, kind):
            if isinstance(node, ast.Call):
                node = node.func
            if not isinstance(node, (ast.Attribute, ast.Name)):
                return
            raw = ast.unparse(node)
            if not re.fullmatch(r"[\w.]+", raw):
                return
            first, _, tail = raw.partition(".")
            base = self.aliases.get(first, mod + "." + first)
            refs.append((self.scope, kind, base + ("." + tail if tail else ""), ""))

        def visit_Call(self, node):
            self.ref(node.func, "CALLS")
            self.generic_visit(node)

        def visit_Import(self, node):
            for alias in node.names:
                local = alias.asname or alias.name.split(".")[0]
                self.aliases[local] = alias.name if alias.asname else local
                refs.append((self.scope, "IMPORTS", alias.name, ""))

        def visit_ImportFrom(self, node):
            prefix = (
                package[: max(0, len(package) - node.level + 1)] if node.level else []
            )
            for a in node.names:
                target = ".".join(filter(None, [*prefix, node.module, a.name]))
                local = a.asname or a.name
                self.aliases[local] = target
                refs.append(
                    (
                        self.scope,
                        "IMPORTS",
                        target,
                        mod + "." + local if self.scope == mod else "",
                    )
                )

        def visit_ClassDef(self, node):
            old = self.scope, self.owner, self.aliases
            self.scope += "." + node.name
            self.aliases = self.aliases.copy()
            if isinstance(node, ast.ClassDef):
                self.owner = self.scope
                for base in node.bases:
                    self.ref(base, "INHERITS")
            else:
                for arg in node.args.args:
                    if arg.arg in ("self", "cls") and self.owner:
                        self.aliases[arg.arg] = self.owner
                    elif isinstance(arg.annotation, ast.Name):
                        t = arg.annotation.id
                        self.aliases[arg.arg] = self.aliases.get(t, mod + "." + t)
                    else:
                        self.aliases[arg.arg] = "?"
            for d in node.decorator_list:
                self.ref(d, "DECORATES")
            for item in node.body:
                self.visit(item)
            self.scope, self.owner, self.aliases = old

        visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef

    Visitor().visit(root)
    return refs
