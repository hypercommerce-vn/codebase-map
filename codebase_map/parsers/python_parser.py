# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Python AST Parser.

Extracts functions, classes, methods, imports, decorators.
"""

from __future__ import annotations

import ast
import builtins
import os
import re
import sys
from bisect import bisect_left
from pathlib import Path
from typing import Any, Iterator

from codebase_map.fingerprint import named_hashes
from codebase_map.graph.models import Edge, EdgeType, LayerType, Node, NodeType
from codebase_map.parsers.base import BaseParser, decode_source

# HC-AI | ticket: FDD-TOOL-CODEMAP
# CM-S2-08: FDD spec linking — parse `# FDD: FDD-XXX-NNN` or `# ticket: FDD-XXX-NNN`
_FDD_PATTERN = re.compile(
    r"#[^\n]*?(?:FDD|ticket)\s*:\s*(FDD-[A-Z]+-[A-Z0-9]+)", re.IGNORECASE
)


def _extract_fdd_annotations(source: str) -> dict[int, str]:
    """Scan source for FDD comment annotations. Returns {line_no: fdd_id}."""
    result: dict[int, str] = {}
    for idx, line in enumerate(source.splitlines(), start=1):
        match = _FDD_PATTERN.search(line)
        if match:
            result[idx] = match.group(1).upper()
    return result


def _find_fdd_for_node(fdd_by_line: dict[int, str], line_start: int) -> str:
    """Find nearest FDD annotation within 5 lines above (or on) the def line."""
    for offset in range(0, 6):
        candidate = fdd_by_line.get(line_start - offset)
        if candidate:
            return candidate
    return ""


# HC-AI | ticket: FDD-TOOL-CODEMAP
# CM-S3-04: Business flow tagging — parse `# flow: name1, name2` comments.
# Anchored: the whole line must be the comment and the comment must start with
# `flow:`, so prose that merely mentions `flow:` (or `workflow:`) is ignored.
_FLOW_PATTERN = re.compile(r"^\s*#\s*flow\s*:\s*([A-Za-z0-9_,\-\s]+)", re.IGNORECASE)


def _extract_flow_annotations(source: str) -> dict[int, list[str]]:
    """Scan source for `# flow: name` comments. Returns {line_no: [flows]}."""
    result: dict[int, list[str]] = {}
    for idx, line in enumerate(source.splitlines(), start=1):
        m = _FLOW_PATTERN.search(line)
        if m:
            flows = [f.strip() for f in m.group(1).split(",") if f.strip()]
            if flows:
                result[idx] = flows
    return result


def _find_flows_for_node(
    flows_by_line: dict[int, list[str]], line_start: int
) -> list[str]:
    """Find nearest flow annotation within 5 lines above (or on) the def line."""
    for offset in range(0, 6):
        cand = flows_by_line.get(line_start - offset)
        if cand:
            return cand
    return []


def _get_docstring(node: ast.AST) -> str:
    """Extract docstring from a function/class/module node."""
    try:
        return ast.get_docstring(node) or ""
    except Exception:
        return ""


def _get_decorator_names(
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
) -> list[str]:
    """Extract decorator names as strings."""
    names: list[str] = []
    for dec in node.decorator_list:
        if isinstance(dec, ast.Name):
            names.append(dec.id)
        elif isinstance(dec, ast.Attribute):
            names.append(ast.unparse(dec))
        elif isinstance(dec, ast.Call):
            if isinstance(dec.func, ast.Name):
                names.append(dec.func.id)
            elif isinstance(dec.func, ast.Attribute):
                names.append(ast.unparse(dec.func))
            else:
                names.append(ast.unparse(dec))
        else:
            names.append(ast.unparse(dec))
    return names


def _get_params(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    """Extract parameter names (skip self/cls)."""
    params: list[str] = []
    for arg in node.args.args:
        if arg.arg not in ("self", "cls"):
            annotation = ""
            if arg.annotation:
                annotation = f": {ast.unparse(arg.annotation)}"
            params.append(f"{arg.arg}{annotation}")
    return params


def _get_return_type(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """Extract return type annotation."""
    if node.returns:
        return ast.unparse(node.returns)
    return ""


# HC-AI | ticket: FDD-TOOL-CODEMAP
def _detect_layer(file_path: str) -> LayerType:
    """Detect architecture layer from file path."""
    path_lower = file_path.lower()
    fname = path_lower.rsplit("/", 1)[-1] if "/" in path_lower else path_lower

    # Router layer
    if "router.py" in fname or "/router" in path_lower:
        return LayerType.ROUTER

    # Service layer (includes client, provider — service-like)
    if "service.py" in fname or "/service" in path_lower:
        return LayerType.SERVICE
    if fname in ("client.py", "provider.py"):
        return LayerType.SERVICE

    # Repository layer
    if "repository.py" in fname or "/repository" in path_lower:
        return LayerType.REPOSITORY

    # Schema layer (Pydantic models, request/response)
    if "schemas.py" in fname or "schema.py" in fname:
        return LayerType.SCHEMA

    # Model layer (SQLAlchemy ORM)
    # HC-AI | ticket: CM-HOTFIX-V2.0.1 (POST-CM-S3-02)
    # Added plural "models.py" to catch HC zns/models.py and similar.
    if "/models/" in path_lower or fname in ("model.py", "models.py"):
        return LayerType.MODEL

    # Test layer
    if fname.startswith("test_") or fname == "conftest.py":
        return LayerType.TEST
    if "/tests/" in path_lower:
        return LayerType.TEST

    # Core layer
    if "/core/" in path_lower:
        return LayerType.CORE

    # Worker layer (Celery tasks)
    if "/workers/" in path_lower or "tasks.py" in fname:
        return LayerType.WORKER

    # HC-AI | ticket: CM-HOTFIX-V2.0.1 (POST-CM-S3-02)
    # Service-like directories: AI agents, adapters, integrations, clients.
    if (
        "/agent/" in path_lower
        or "/agents/" in path_lower
        or "/adapters/" in path_lower
        or "/integrations/" in path_lower
        or "/clients/" in path_lower
        or "/handlers/" in path_lower
    ):
        return LayerType.SERVICE

    # HC-AI | ticket: CM-HOTFIX-V2.0.1 (POST-CM-S3-02)
    # Router-like directories beyond router.py naming.
    if (
        "/endpoints/" in path_lower
        or "/webhooks/" in path_lower
        or "/api/" in path_lower
    ):
        return LayerType.ROUTER

    # Util layer — broad catch for helper/utility patterns
    _util_patterns = (
        "utils",
        "helpers",
        "mapper",
        "normalizer",
        "processor",
        "analyzer",
        "pipeline",
        "matcher",
        "builder",
        "engine",
        "resolver",
        "extractor",
        "evaluator",
        "recommendation",
        "context_manager",
        "template_engine",
        "stream_processor",
        "trigger_engine",
        "plan_gating",
        "sepay_webhook",
        "tools",
    )
    for pattern in _util_patterns:
        if pattern in fname or pattern in path_lower:
            return LayerType.UTIL

    # Main entry point
    if fname == "main.py" or fname == "__init__.py":
        return LayerType.UTIL

    # HC-AI | ticket: CM-HOTFIX-V2.0.1 (POST-CM-S3-02)
    # Additional common Python conventions.
    if (
        "/parsers/" in path_lower
        or "parser.py" in fname
        or "/graph/" in path_lower
        or "/exporters/" in path_lower
        or "exporter.py" in fname
        or "/commands/" in path_lower
        or "/queries/" in path_lower
        or "/dto/" in path_lower
        or "/middleware" in path_lower
        or "/validators/" in path_lower
        or "/licensing/" in path_lower
    ):
        return LayerType.UTIL
    if (
        "/cli" in path_lower
        or fname == "cli.py"
        or fname == "__main__.py"
        or fname == "config.py"
        or "/dependencies/" in path_lower
        or "/config/" in path_lower
    ):
        return LayerType.CORE
    if (
        "/exceptions/" in path_lower
        or "exceptions.py" in fname
        or "errors.py" in fname
        or "/events/" in path_lower
        or "/entities/" in path_lower
        or "/domain/" in path_lower
        or "constants.py" in fname
        or "enums.py" in fname
    ):
        return LayerType.CORE

    # Last-resort fallback: any .py file → UTIL rather than UNKNOWN.
    # Keeps the graph actionable; refine with more specific rules above.
    if fname.endswith(".py"):
        return LayerType.UTIL

    return LayerType.UNKNOWN


def _detect_domain(file_path: str) -> str:
    """Detect module domain from file path."""
    domains = [
        "crm",
        "cdp",
        "ecommerce",
        "private_traffic",
        "auth",
        "admin",
        "billing",
    ]
    path_lower = file_path.lower()
    for domain in domains:
        if f"/{domain}/" in path_lower or f"/{domain}\\" in path_lower:
            return domain
    if "/core/" in path_lower:
        return "core"
    if "/workers/" in path_lower:
        return "worker"
    if "/models/" in path_lower:
        return "model"
    return "other"


def _file_to_module_id(file_path: str, base_module: str = "") -> str:
    """Convert file path to Python module-style ID.

    e.g. backend/app/modules/crm/customers/service.py
         -> app.modules.crm.customers.service
    """
    # Remove .py extension
    module_path = file_path.replace(".py", "").replace("/", ".").replace("\\", ".")

    # If base_module specified, trim path up to and including the base
    if base_module:
        idx = module_path.find(base_module)
        if idx >= 0:
            module_path = module_path[idx:]

    # Clean up leading dots
    return module_path.strip(".")


# HC-AI | ticket: FDD-TOOL-CODEMAP
# VIBE-102: content fingerprint per node, used by the snapshot diff to see
# edits that leave the signature alone.
def _add_body_hashes(nodes: list[Node], lines: list[str]) -> None:
    """Store ``metadata["body_hash"]`` on every node.

    A class is hashed without the lines of its methods, so editing a method
    changes that method's fingerprint only.
    """
    hashes = named_hashes(
        lines, [(n.id, n.line_start, n.line_end) for n in nodes], keep_indent=True
    )
    for node in nodes:
        node.metadata["body_hash"] = hashes[node.id]


# HC-AI | ticket: FDD-TOOL-CODEMAP
def _statements(tree: ast.AST) -> Iterator[ast.AST]:
    """The statements under ``tree``; none is ever inside an expression."""
    queue = [tree]
    for node in queue:
        yield node
        for name in ("body", "handlers", "orelse", "finalbody", "cases"):
            children = getattr(node, name, None)
            if isinstance(children, list):
                queue.extend(children)


def _is_dynamic(call: ast.Call) -> bool:
    """True for `getattr(self, name)`, where the name is not written out."""
    return (
        len(call.args) > 1
        and isinstance(call.args[0], ast.Name)
        and call.args[0].id in ("self", "cls")
        and not isinstance(call.args[1], ast.Constant)
    )


_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


# HC-AI | ticket: FDD-TOOL-CODEMAP
# ─────────────────────────────────────────────────────────────────────
# STACK-103: functions that are passed on instead of called
# ─────────────────────────────────────────────────────────────────────
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
# Fields of an expression or a statement that hold a value handed on as it is
_VALUE_FIELDS: dict[type, tuple[str, ...]] = {
    ast.List: ("elts",),
    ast.Tuple: ("elts",),
    ast.Set: ("elts",),
    ast.Dict: ("values",),
    ast.Return: ("value",),
    ast.Yield: ("value",),
    ast.Assign: ("value",),
    ast.AnnAssign: ("value",),
    ast.NamedExpr: ("value",),
    ast.Lambda: ("body",),
    ast.arguments: ("defaults", "kw_defaults"),
    ast.ListComp: ("elt",),
    ast.SetComp: ("elt",),
    ast.GeneratorExp: ("elt",),
    ast.DictComp: ("value",),
}
# Statements and patterns that give a name a value, with the field of the name.
# The last ones are not in Python 3.9.
_NAMING_FIELDS: dict[str, str] = {
    "FunctionDef": "name",
    "AsyncFunctionDef": "name",
    "ClassDef": "name",
    "ExceptHandler": "name",
    "arg": "arg",
    "MatchAs": "name",
    "MatchStar": "name",
    "MatchMapping": "rest",
    "TypeVar": "name",
    "ParamSpec": "name",
    "TypeVarTuple": "name",
}
_NAMING = {
    getattr(ast, kind): field
    for kind, field in _NAMING_FIELDS.items()
    if hasattr(ast, kind)
}
# Calls whose arguments are types
_TYPE_CALLS = {"NamedTuple", "NewType", "ParamSpec", "TypeAliasType", "TypeVar"}
_TYPE_CALLS |= {"TypedDict", "assert_type"}

# Code whose value can end up anywhere, with the field of that value
_GIVES_AWAY = {ast.Return: "value", ast.Yield: "value", ast.YieldFrom: "value"}
_GIVES_AWAY[ast.comprehension] = "iter"
# Not in Python 3.9
_GIVES_AWAY |= {
    getattr(ast, kind): field
    for kind, field in (("Match", "subject"), ("TypeAlias", "value"))
    if hasattr(ast, kind)
}
_MOVES = {ast.For, ast.AsyncFor, ast.withitem, ast.NamedExpr, ast.arguments}
_MOVES |= {*_GIVES_AWAY, *_FUNCTIONS, *_COMPREHENSIONS}
# Methods that put what they are given into the object they are called on
_ADDS = {"append", "appendleft", "add", "insert", "extend", "extendleft", "update"}
_ADDS |= {"setdefault", "push", "put", "put_nowait", "__setitem__", "__ior__", "set"}
# Methods that give out what is in the object
_GIVES = {"get", "setdefault", "pop", "popleft", "values", "items", "__getitem__"}
# Functions that keep or pass on an argument where a reader cannot be recognised
_HIDES = {"setattr", "__setattr__", "patch", "object", "dict", "set_defaults"}
_HIDES |= {"SimpleNamespace", "Namespace", "replace", "_replace", "heappush"}
_HIDES |= {"insort", "insort_left", "insort_right", "setitem", "map", "partial"}
_HIDES |= {"type"}  # `type("Bot", (), {"on_a": save})`
# Functions whose result says something about a value and does not hold it
_TELLS = {"isinstance", "issubclass", "len", "bool", "str", "repr", "callable"}
_TELLS |= {"hasattr", "id", "hash", "print"}
_SORTS = {"sorted", "min", "max", "sort", "groupby"}  # with `key=save`
# A parameter with such a default gets what the function returns
_INJECTS = {"Depends", "Security"}
_BUILTINS = frozenset(dir(builtins))


def _stdlib_names() -> frozenset[str]:
    """Names of the modules that come with Python."""
    names = getattr(sys, "stdlib_module_names", None)  # not in Python 3.9
    if names is None:
        folder = os.listdir(os.path.dirname(os.__file__))
        names = {*sys.builtin_module_names, *(name.split(".")[0] for name in folder)}
    return frozenset(names)


STDLIB = _stdlib_names()

# What a name stands for: an import as (target, exact, known), where ``exact`` says
# that the target is a module id and ``known`` how many of its words surely name a
# module (`bus` in `from shop import bus` may be an object); DEFINED; the id of the
# one tree node that gives it a value; or UNSURE when there are several.
_Bound = dict[str, Any]
_DEFINED = "defined"
_UNSURE = None
_FREE = object()  # not in the table


def _bind(table: _Bound, name: str, what: Any) -> None:
    table[name] = what if table.get(name, what) == what else _UNSURE


def _bind_imports(
    table: _Bound, node: ast.Import | ast.ImportFrom, module_id: str
) -> None:
    if isinstance(node, ast.Import):
        for alias in node.names:
            root = alias.name if alias.asname else alias.name.split(".")[0]
            _bind(table, alias.asname or root, (root, False, 1))
        return
    module = node.module or ""
    parents = module_id.split(".")
    if node.level:
        package = parents[: -node.level]
        module = ".".join(package + ([module] if module else []))
    known = len(module.split(".")) if module else 0
    for alias in node.names:
        if alias.name == "*":
            continue
        target = f"{module}.{alias.name}" if module else alias.name
        what = (target, bool(node.level), known)
        # `from ..db import x` in the top folder of the map leaves the map
        outside = node.level > len(parents)
        _bind(table, alias.asname or alias.name, _UNSURE if outside else what)


class _Scan:
    """What one walk over a piece of code finds."""

    __slots__ = ("calls", "called", "values", "assignments", "bound", "imports")
    __slots__ += ("shared", "receiver", "attributes", "inner", "moves")

    def __init__(self, root: ast.AST) -> None:
        self.calls: list[ast.Call] = []
        self.called: list[tuple[ast.expr, str]] = []  # (what, target of the edge)
        self.values: list[ast.expr] = []  # names handed on, `save` or `api.save`
        self.assignments: list[ast.stmt] = []
        self.moves: list[ast.AST] = []  # of the kinds in ``_MOVES``
        self.imports: list[ast.Import | ast.ImportFrom] = []
        # Names given a value anywhere inside. Those of a nested function, a lambda
        # or a comprehension are not kept apart: such a name is not followed.
        self.bound: _Bound = {}
        self.shared: set[str] = set()  # declared `global`
        self.receiver = _receiver(root)  # `self`, unless that is given another value
        self.attributes: set[str] = set()  # given a value: `self.save = x`
        self.inner: list[ast.AST] | None = None  # see ``_in_function``
        types: set[int] = set()  # lists and tuples that hold types
        queue: list[ast.AST] = [root]
        for node in queue:  # grows while it is read
            kind = type(node)
            if kind is ast.Name:
                if type(node.ctx) is not ast.Load:
                    _bind(self.bound, node.id, id(node))
                continue
            if kind is ast.Constant:
                continue
            if kind is ast.Attribute:
                if type(node.ctx) is not ast.Load:
                    self.attributes.add(node.attr)
                queue.append(node.value)
                continue
            if kind is ast.Call:
                self.calls.append(node)
                self._pass_on(_arguments(node, types))
            elif kind in _VALUE_FIELDS:
                if kind is ast.Assign or kind is ast.AnnAssign:
                    self.assignments.append(node)
                if id(node) not in types:
                    for name in _VALUE_FIELDS[kind]:
                        value = getattr(node, name)
                        self._pass_on(value if type(value) is list else [value])
            elif kind is ast.Subscript:
                # `Dict[str, Order]`, `Callable[[Order], None]`
                types.add(id(node.slice))
                types.update(map(id, getattr(node.slice, "elts", ())))
            elif kind is ast.AugAssign:
                self.assignments.append(node)
            elif kind is ast.Import or kind is ast.ImportFrom:
                self.imports.append(node)
                continue
            elif kind is ast.Global or kind is ast.Nonlocal:
                self.bound.update(dict.fromkeys(node.names, _UNSURE))
                if kind is ast.Global:
                    self.shared.update(node.names)
                continue
            if kind in _MOVES:
                self.moves.append(node)
            if kind in _NAMING and node is not root:
                name = getattr(node, _NAMING[kind])
                if name:
                    _bind(self.bound, name, id(node))
            for name in node._fields:
                value = getattr(node, name, None)
                if type(value) is list:
                    queue.extend(item for item in value if isinstance(item, ast.AST))
                elif name != "ctx" and isinstance(value, ast.AST):
                    queue.append(value)
        if self.bound.get(self.receiver) is _UNSURE:
            self.receiver = ""

    def _pass_on(self, values: list[Any]) -> None:
        for value in values:
            kind = type(value)
            if kind is ast.Name or kind is ast.Attribute:
                if type(value.ctx) is ast.Load:
                    self.values.append(value)
            elif kind is ast.IfExp:
                self._pass_on([value.body, value.orelse])
            elif kind is ast.BoolOp:
                self._pass_on(value.values)


def _arguments(call: ast.Call, types: set[int]) -> list[ast.expr]:
    """What a call is given, without the types in `cast(Order, x)`."""
    func = call.func
    name = getattr(func, "attr", None) or getattr(func, "id", "")
    if name in _TYPE_CALLS:
        types.update(id(node) for node in ast.walk(call))
        return []
    args, keywords = call.args, call.keywords
    if name == "cast":
        args, keywords = args[1:], [item for item in keywords if item.arg != "typ"]
    return [*args, *(item.value for item in keywords)] if keywords else args


def _dotted(node: ast.AST) -> str:
    """``a.b.c`` of a name or a chain of attributes, else ""."""
    parts: list[str] = []
    while type(node) is ast.Attribute:
        parts.append(node.attr)
        node = node.value
    if type(node) is not ast.Name:
        return ""
    parts.append(node.id)
    return ".".join(reversed(parts))


def _wrapped(value: ast.AST) -> Iterator[ast.AST]:
    """The names `value` is made of when it wraps a function.

    ``_load`` in `_load`, `cache(_load)` and `retry(3)(_load)`, but not in
    `[_load]`: a list is not called.
    """
    if isinstance(value, (ast.Name, ast.Attribute)):
        yield value
    elif isinstance(value, ast.Call):
        if isinstance(value.func, ast.Call):
            yield from _wrapped(value.func)
        for item in _arguments(value, set()):
            yield from _wrapped(item)


def _start(node: ast.AST) -> tuple[int, int]:
    return node.lineno, node.col_offset


def _holds(outer: ast.AST, inner: ast.AST) -> bool:
    end = (outer.end_lineno, outer.end_col_offset)
    return _start(outer) <= _start(inner) < end


# (id of the owner, its code, what is in the code, the class around it)
_Piece = tuple[str, ast.AST, _Scan, Any]


class _ValueUses:
    """Finds what the names a file hands on stand for (STACK-103).

    The parser gives it every piece of code it reads. Once the whole file is
    known, ``edges`` returns a CALLS edge with ``via: value`` for each name that
    may be a function. A name that has more than one meaning gets none. The builder
    keeps the edges that lead to a function of the project (``_PythonNames``).
    """

    def __init__(self, tree: ast.Module, module_id: str, source: str) -> None:
        self._tree = tree
        self._module_id = module_id
        self._lines = [] if source.isascii() else source.splitlines()
        self._pieces: list[_Piece] = []
        self._module: _Bound = {}
        self._classes: dict[str, _Bound] = {}
        self._attributes: dict[str, set[str]] = {}  # class -> set on its objects
        self._bodies: set[int] = set()  # pieces that are a module or class body
        # `Class.name` or `name` of what one assignment puts a function in
        self._kept: set[str] = set()
        self._has_global = "global " in source
        # Every import that gives a name of the module a value, and `import *`
        self._imported: dict[str, list[tuple[str, bool, int]]] = {}
        self._stars: list[tuple[str, bool, int]] = []
        star = 0
        for item in tree.body:
            if isinstance(item, (ast.Import, ast.ImportFrom)):
                self._note_import(item)
                if item.names[0].name == "*":
                    # may replace any name that is there already
                    self._module.update(dict.fromkeys(self._module, _UNSURE))
                    star = item.lineno
                else:
                    _bind_imports(self._module, item, module_id)
        self._define(self._module, tree.body)
        for item in tree.body:
            if isinstance(item, _DEFINITIONS) and item.lineno < star:
                self._module[item.name] = _UNSURE

    def _note_import(self, node: ast.Import | ast.ImportFrom) -> None:
        table: _Bound = {}
        _bind_imports(table, node, self._module_id)
        for name, what in table.items():
            if what:
                self._imported.setdefault(name, []).append(what)
        if node.names[0].name == "*":
            node = ast.ImportFrom(node.module, [ast.alias(".")], node.level)
            _bind_imports(table, node, self._module_id)
            if table["."]:
                target, exact, known = table["."]
                self._stars.append((target[: -len("..")], exact, known))

    def split_module(
        self,
    ) -> tuple[ast.Module, _Scan, list[tuple[Any, str]]]:
        """The code outside functions, a walk over it, and the lambdas with a name.

        A lambda is part of the first when its name has another meaning as well.
        """
        named: dict[str, ast.stmt] = {}
        twice: set[str] = set(self._module)
        rest: list[ast.stmt] = []
        for stmt in self._tree.body:
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)) and (
                isinstance(stmt.value, ast.Lambda)
            ):
                targets = _targets(stmt)
                if len(targets) == 1 and isinstance(targets[0], ast.Name):
                    name = targets[0].id
                    twice.update([name] if name in named else ())
                    named[name] = stmt
        while True:
            lambdas = {id(s): n for n, s in named.items() if n not in twice}
            rest = [
                stmt
                for stmt in self._tree.body
                if not isinstance(stmt, _DEFINITIONS + (ast.Import, ast.ImportFrom))
                and id(stmt) not in lambdas
            ]
            holder = ast.Module(body=rest, type_ignores=[])
            scan = _Scan(holder)
            again = {name for name in lambdas.values() if name in scan.bound}
            if not again:
                break
            twice |= again
        for name in lambdas.values():
            self._module[name] = _DEFINED
        self.add(self._module_id, holder, scan, None, body=True)
        return holder, scan, [(named[name], name) for name in lambdas.values()]

    def add(
        self,
        owner_id: str,
        code: ast.AST,
        scan: _Scan,
        within: ast.ClassDef | None,
        body: bool = False,
    ) -> None:
        for node in scan.imports:
            _bind_imports(scan.bound, node, self._module_id)
            if body and not within:
                self._note_import(node)
        self._pieces.append((owner_id, code, scan, within))
        if body:
            self._bodies.add(id(scan))
            table = self._class_names(within) if within else self._module
            again = {id(node) for node in map(_wraps_itself, scan.assignments) if node}
            for name, what in scan.bound.items():
                if table.get(name) != _DEFINED or what not in again:
                    _bind(table, name, what)
        elif isinstance(code, _FUNCTIONS):
            # Defaults are worked out before the function has its own names
            args = code.args
            defaults = [item for item in args.defaults + args.kw_defaults if item]
            if any(type(item) is not ast.Constant for item in defaults):
                outside = ast.Tuple(elts=defaults, ctx=ast.Load())
                self._pieces.append((owner_id, outside, _Scan(outside), within))

    # ── names ────────────────────────────────────────────────────────
    @staticmethod
    def _define(table: _Bound, body: list[ast.stmt]) -> None:
        """Enter the functions and classes of a body, but not one with two forms."""
        partial: set[str] = set()  # `@overload` comes before the real one
        for item in body:
            if not isinstance(item, _DEFINITIONS):
                continue
            decorators = _get_decorator_names(item)
            again = any(name.startswith(f"{item.name}.") for name in decorators)
            if item.name in partial or again:  # `@total.setter`
                table[item.name] = _DEFINED
            else:
                what = _DEFINED if item.name not in table else id(item)
                _bind(table, item.name, what)
            partial.discard(item.name)
            if any(name.split(".")[-1] == "overload" for name in decorators):
                partial.add(item.name)

    def _class_names(self, node: ast.ClassDef) -> _Bound:
        if node.name not in self._classes:
            self._classes[node.name] = {}
            self._define(self._classes[node.name], node.body)
        return self._classes[node.name]

    def _set_on(self, node: ast.ClassDef) -> set[str]:
        """Attributes that the code of a class gives a value: `self.save = x`."""
        if node.name not in self._attributes:
            found: set[str] = set()
            for _owner, _code, scan, within in self._pieces:
                if within is node:
                    found |= scan.attributes
            for item in node.body:  # methods that are not in the graph
                if isinstance(item, _DEFINITIONS) and item.name.startswith("__"):
                    found |= _Scan(item).attributes
            self._attributes[node.name] = found
        return self._attributes[node.name]

    def _meaning(
        self,
        name: str,
        value: ast.AST,
        piece: _Piece,
    ) -> tuple[str, bool, int] | None:
        """What the first word of a name stands for, None when unsure."""
        _owner, code, scan, within = piece
        in_module = self._module.get(name, _FREE)
        if id(scan) not in self._bodies and name in scan.bound:
            found = scan.bound[name]
            same = in_module is _FREE or in_module == found
            return found if isinstance(found, tuple) and same else None
        if within and name in self._class_names(within):
            if not isinstance(code, _FUNCTIONS):
                if _in_function(scan, value):
                    return None  # does not see the names of the class
                what = self._class_names(within)[name]
                return self._target(what, f"{within.name}.{name}")
            if _start(value) < _start(code.body[0]):
                return None  # in the header, which is read with the class
        return self._target(in_module, name)

    def _target(self, what: Any, name: str) -> tuple[str, bool, int] | None:
        if isinstance(what, tuple):
            return what
        if what == _DEFINED or (what is not _UNSURE and name in self._kept):
            return f"{self._module_id}.{name}", True, self._module_id.count(".") + 1
        return None

    def _resolve(
        self,
        value: ast.AST,
        piece: _Piece,
    ) -> tuple[str, bool, int] | None:
        """The function a value may be, as ``(target, exact, known)``."""
        written = _dotted(value)
        root, _, rest = written.partition(".")
        _owner, _code, scan, within = piece
        if within and rest and root == scan.receiver:
            table = self._class_names(within)
            if "." in rest or rest not in table or rest in self._set_on(within):
                return None
            return self._target(table[rest], f"{within.name}.{rest}")
        if not root:
            return None
        found = self._meaning(root, value, piece)
        if found and rest:
            return (f"{found[0]}.{rest}", *found[1:])
        return found

    def _exports(self) -> list[str] | None:
        """The names in ``__all__``, None when they are not simply listed."""
        if "__all__" not in self._module:
            return None
        found: list[str] | None = None
        for stmt in self._tree.body:
            if isinstance(stmt, _DEFINITIONS + (ast.Import, ast.ImportFrom)):
                continue
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)) and stmt.value:
                if [_dotted(target) for target in _targets(stmt)] == ["__all__"]:
                    items = getattr(stmt.value, "elts", [None])
                    names = [_text_of(item) for item in items]
                    if found is not None or "" in names:
                        return None
                    found = names
            elif any(getattr(n, "id", "") == "__all__" for n in ast.walk(stmt)):
                return None  # `__all__ += other.__all__`
        return found

    def is_body(self, scan: _Scan) -> bool:
        return id(scan) in self._bodies

    def has(self, within: ast.ClassDef, name: str) -> bool:
        """True when the body of a class gives ``name`` a value."""
        return name in self._class_names(within)

    def is_variable(self, name: str) -> bool:
        """True when ``name`` may be a variable of the module."""
        return name in self._module or bool(self._stars)

    def imported(self, value: ast.AST, piece: _Piece) -> list[tuple[str, bool, int]]:
        """What `config.db` may be when `config` is imported."""
        root, _, rest = _dotted(value).partition(".")
        scan = piece[2]
        if id(scan) not in self._bodies and root in scan.bound:
            what = scan.bound[root]
            found = [what] if isinstance(what, tuple) else []
        else:
            found = self._imported.get(root, [])
        return [(f"{f[0]}.{rest}" if rest else f[0], *f[1:]) for f in found]

    def callee(self, func: ast.AST, piece: _Piece) -> list[Any] | None:
        """``[name, target, exact, known]`` of a call that is given a function.

        None when a variable or an expression is called: that may be any function.
        """
        while isinstance(func, ast.Call):  # `register("a")(save)`
            func = func.func
        if not isinstance(func, (ast.Name, ast.Attribute)):
            return None  # `HANDLERS[key](save)`
        name = getattr(func, "attr", None) or getattr(func, "id", "")
        found = self._resolve(func, piece)
        if found or not isinstance(func, ast.Name):
            return [name, *(found or ("", False, 0))]
        if name in piece[2].bound or self.is_variable(name):
            return None
        return [name, name if name in _BUILTINS else "", False, 0]

    # ── the result ───────────────────────────────────────────────────
    def edges(self, import_map: dict[str, str]) -> list[Edge]:
        """The edges, and one record of what the names of the file stand for."""
        self.note_globals()
        found: list[Edge] = []
        # Bodies first, for they tell which names are given a function

        def order(piece: _Piece) -> tuple[bool, bool]:
            return id(piece[2]) not in self._bodies, piece[3] is not None

        for piece in sorted(self._pieces, key=order):
            found += self._edges_of(piece)
        return [*found, self.record(import_map)]

    def note_globals(self) -> None:
        """A name that a function declares `global` may be given a value there."""
        for node in _statements(self._tree) if self._has_global else ():
            if isinstance(node, ast.Global):
                self._module.update(dict.fromkeys(node.names, _UNSURE))

    def _edges_of(self, piece: _Piece) -> list[Edge]:
        owner_id, _code, scan, within = piece
        body = id(scan) in self._bodies
        values = sorted(scan.values, key=_start) if body else scan.values
        resolved = [(value, self._resolve(value, piece)) for value in values]
        known = [
            (value, meaning)
            for value, meaning in resolved
            if meaning and (meaning[1] or meaning[0].split(".")[0] not in STDLIB)
        ]
        if not known:
            return []
        found: dict[tuple, Edge] = {}
        stored = _Storage(self, piece).of([value for value, _ in known])
        for value, meaning in known:
            stmt, info, text = stored[id(value)]
            named = self._name_given(stmt, value, within) if body and stmt else {}
            key = (meaning, stmt and id(stmt), named.get("how"), text)
            if key not in found:
                metadata: dict[str, Any] = {"via": "value", "is": list(meaning[1:])}
                metadata["at"] = []
                if body and not within:
                    metadata["module"] = True
                metadata.update(info, **named)
                found[key] = Edge(owner_id, meaning[0], EdgeType.CALLS, metadata)
            found[key].metadata["at"].append(self._place(value))
        return list(found.values())

    def _name_given(
        self, stmt: ast.stmt, value: ast.AST, within: ast.ClassDef | None
    ) -> dict[str, str]:
        """``{"as": name, "how": ...}`` when the statement is all that gives a name
        its value: "same" for `run = save`, "call" for `run = cache(save)`."""
        targets = _targets(stmt)
        if len(targets) != 1 or not isinstance(targets[0], ast.Name):
            return {}
        name = targets[0].id
        table = self._class_names(within) if within else self._module
        if table.get(name) != id(targets[0]):
            return {}
        if within and name in self._set_on(within):
            return {}
        full = f"{within.name}.{name}" if within else name
        self._kept.add(full)
        if stmt.value is value:
            return {"as": full, "how": "same"}
        wrapped = any(item is value for item in _wrapped(stmt.value))
        return {"as": full, "how": "call" if wrapped else "inside"}

    def _place(self, value: ast.AST) -> list[Any]:
        """``[line, column, word]`` of the last word of a name, in characters."""
        if isinstance(value, ast.Name):
            line, column, word = value.lineno, value.col_offset, value.id
        else:
            line, word = value.end_lineno, value.attr
            column = value.end_col_offset - len(word.encode())
        if self._lines and line <= len(self._lines):
            before = self._lines[line - 1].encode()[:column]
            column = len(before.decode(errors="replace"))
        return [line, column, word]

    def record(self, import_map: dict[str, str]) -> Edge:
        """What the builder has to know about the names of this file.

        ``imports``: names of the module that are imports, for code that gets a
        function through this file. ``unsure``: functions whose name has another
        meaning as well. ``hidden``: ``[caller, target]`` of calls made through a
        name that is not the import or the function the target says. ``inner``:
        the imports inside functions. ``variables``: names of the module that are
        given a value, ``maybe`` with the imports that are one of their meanings.
        ``stars``: modules of `import *`. ``exports``: what `import *` takes from
        this file, None for every name.
        """
        unsure = [
            item.name
            for item in self._tree.body
            if isinstance(item, _DEFINITIONS) and self._module[item.name] != _DEFINED
        ]
        for name, table in self._classes.items():
            unsure += [f"{name}.{k}" for k, what in table.items() if what is _UNSURE]
        hidden: list[list[str]] = []
        inner: dict[str, list[Any]] = {}
        for piece in self._pieces:
            owner_id, _code, scan, within = piece
            for name in scan.bound if scan.imports else ():
                if isinstance(scan.bound[name], tuple):
                    inner[name] = list(scan.bound[name])
            for func, target in scan.called:
                written = _dotted(func)
                root, _, rest = written.partition(".")
                if root in ("self", "cls"):
                    if within and f"{within.name}.{rest}" in self._kept:
                        if root != scan.receiver:
                            hidden.append([owner_id, target])
                    continue
                imported = import_map.get(root)
                if not imported and not {root, written} & self._kept:
                    continue
                meaning = self._meaning(root, func, piece)
                if not meaning or (imported and meaning[0] != imported):
                    hidden.append([owner_id, target])
        names: dict[str, list[Any]] = {}
        maybe: dict[str, list[Any]] = {}
        variables: list[str] = []
        for name, what in self._module.items():
            if isinstance(what, tuple):
                names[name] = list(what)
            elif what != _DEFINED:
                variables.append(name)
                if name in self._imported:
                    maybe[name] = [list(item) for item in self._imported[name]]
        metadata = {"via": "names", "imports": names, "unsure": unsure}
        metadata.update(hidden=hidden, inner=inner, variables=variables, maybe=maybe)
        metadata["exports"] = self._exports()
        metadata["stars"] = [list(item) for item in self._stars]
        return Edge(self._module_id, "", EdgeType.CALLS, metadata)


def _targets(stmt: Any) -> list[ast.expr]:
    return stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]


# (start, end, kind, what) of code whose value goes somewhere
_Region = tuple[tuple[int, int], tuple[int, int], str, Any]


class _Storage:
    """Says where a function is put when it is handed on (STACK-103).

    A variable of the module or an attribute is an ``into`` of the result: the
    builder looks for the places that read it. A call is in ``handed``. All else (a
    variable of a function, a default, a returned value) is ``open``: the place
    keeps its warning, because who gets the function from there is not known.
    """

    def __init__(self, uses: _ValueUses, piece: _Piece) -> None:
        self._uses = uses
        self._piece = piece
        code, scan = piece[1], piece[2]
        self._default = isinstance(code, ast.Tuple)  # see ``_ValueUses.add``
        regions: list[_Region] = []

        def add(value: ast.AST | None, kind: str, what: Any = None) -> None:
            if value:
                end = (value.end_lineno, value.end_col_offset)
                regions.append((_start(value), end, kind, what))

        for stmt in scan.assignments:
            add(stmt.value, "assign", stmt)
        for node in scan.moves:
            kind = type(node)
            if kind is ast.arguments:
                for value in (*node.defaults, *node.kw_defaults):
                    add(value, "default")
            elif kind is ast.For or kind is ast.AsyncFor:
                add(node.iter, "target", node.target)
            elif kind is ast.withitem:
                add(node.context_expr, "target", node.optional_vars)
            elif kind is ast.NamedExpr:
                add(node.value, "target", node.target)
            elif kind in _GIVES_AWAY:
                add(getattr(node, _GIVES_AWAY[kind]), "open")
        if type(code) is ast.Lambda:
            add(code.body, "open")
        for call in scan.calls:
            if call.args or call.keywords:
                func = call.func
                start = (func.end_lineno, func.end_col_offset)
                end = (call.end_lineno, call.end_col_offset)
                regions.append((start, end, "call", call))
        regions.sort(key=lambda r: (r[0], (-r[1][0], -r[1][1])))
        self._regions = regions

    def of(self, values: list[ast.expr]) -> dict[int, tuple[Any, dict[str, Any], str]]:
        """``{id of a value: (the assignment around it, the result, a key)}``."""
        found: dict[int, tuple[Any, dict[str, Any], str]] = {}
        same: dict[tuple, tuple[dict[str, Any], str]] = {}
        regions, count, i = self._regions, len(self._regions), 0
        stack: list[_Region] = []
        for value in sorted(values, key=_start):
            at = _start(value)
            while i < count and regions[i][0] <= at:
                while stack and stack[-1][1] <= regions[i][0]:
                    stack.pop()
                stack.append(regions[i])
                i += 1
            while stack and stack[-1][1] <= at:
                stack.pop()
            around = [r for r in reversed(stack) if at < r[1]]  # the closest first
            stmt = next((r[3] for r in around if r[2] == "assign"), None)
            first = [_is_first(r[3], value) for r in around if r[2] == "call"]
            key = (*map(id, around), *first)
            if key not in same:
                self._into: set[Any] = set()
                self._handed: list[Any] = []
                self._open = False
                self._look(value, around)
                info: dict[str, Any] = {}
                if self._into:
                    info["into"] = sorted(self._into, key=str)
                if self._handed:
                    info["handed"] = self._handed
                if self._open:
                    info["open"] = True
                same[key] = info, str(info)
            found[id(value)] = stmt, *same[key]
        return found

    def _look(self, value: ast.expr, around: list[_Region]) -> None:
        injected = False
        for _, _, kind, what in around:
            if kind == "call":
                func = what.func
                name = getattr(func, "attr", None) or getattr(func, "id", "")
                if name in _TELLS and isinstance(func, ast.Name):
                    return
                if name in _SORTS and any(
                    item.arg == "key" and _holds(item.value, value)
                    for item in what.keywords
                ):
                    return
                if name in _HIDES and not _is_first(what, value):
                    self._open = True
                elif name in _ADDS and isinstance(func, ast.Attribute):
                    self._add(func.value)
                callee = self._uses.callee(func, self._piece)
                if callee is None:
                    self._open = True
                elif callee not in self._handed and callee[1] not in _BUILTINS:
                    self._handed.append(callee)
                injected = injected or name in _INJECTS
            elif kind == "assign":
                for target in _targets(what):
                    self._put(target)
            elif kind == "target":
                self._put(what)
            elif kind == "open" or not injected:
                self._open = True
        if self._default and not injected:
            self._open = True

    def _put(self, target: ast.AST | None) -> None:
        """``target`` is given the value."""
        within = self._piece[3]
        if isinstance(target, (ast.Tuple, ast.List)):
            for item in target.elts:
                self._put(item)
        elif isinstance(target, ast.Starred):
            self._put(target.value)
        elif isinstance(target, ast.Subscript):
            self._add(target.value)
        elif isinstance(target, ast.Attribute):
            self._into.add(f".{target.attr}")
            for module in self._uses.imported(target.value, self._piece):
                self._into.add((f"{module[0]}.{target.attr}", *module[1:]))
            if not _dotted(target):
                self._open = True  # `sys.modules["app"].HANDLER = save`
        elif isinstance(target, ast.Name):
            if self._in_body() and within:
                self._into.add(f".{target.id}")
                if any("Enum" in _dotted(base) for base in within.bases):
                    self._open = True  # `for item in Color` reads it as well
            elif self._in_body() or target.id in self._piece[2].shared:
                self._into.add(target.id)
            else:
                self._open = True

    def _add(self, container: ast.AST) -> None:
        """The value is put into the object that ``container`` is."""
        while isinstance(container, ast.Subscript) or (
            isinstance(container, ast.Call)
            and isinstance(container.func, ast.Attribute)
            and container.func.attr in _GIVES
        ):  # `HOOKS.setdefault("a", [])`
            if isinstance(container, ast.Call):
                container = container.func
            container = container.value
        if isinstance(container, ast.Name):
            name, within, scan = container.id, self._piece[3], self._piece[2]
            if self._in_body() and within and self._uses.has(within, name):
                self._into.add(f".{name}")
            elif self._uses.is_variable(name) and (
                self._in_body() or name not in scan.bound or name in scan.shared
            ):
                self._into.add(name)
            else:
                self._open = True
        elif isinstance(container, ast.Attribute) and container.attr != "__dict__":
            self._put(container)
        else:
            self._open = True

    def _in_body(self) -> bool:
        return self._uses.is_body(self._piece[2])


def _is_first(call: ast.Call, value: ast.AST) -> bool:
    return bool(call.args) and _holds(call.args[0], value)


def _text_of(node: ast.AST) -> str:
    return node.value if isinstance(getattr(node, "value", None), str) else ""


def _wraps_itself(stmt: Any) -> ast.AST | None:
    """The target of `save = cache(save)`, which is still that function."""
    targets = _targets(stmt)
    if len(targets) != 1 or not isinstance(targets[0], ast.Name):
        return None
    names = [_dotted(item) for item in _wrapped(stmt.value)]
    return targets[0] if names == [targets[0].id] else None


def _receiver(code: ast.AST) -> str:
    """The name a method has for its object or class: `self`, `cls`."""
    if not isinstance(code, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return ""
    args = code.args.posonlyargs + code.args.args
    static = any(getattr(d, "id", "") == "staticmethod" for d in code.decorator_list)
    return args[0].arg if args and not static else ""


def _in_function(scan: _Scan, value: ast.AST) -> bool:
    """True when a function or a comprehension inside the code holds ``value``."""
    if scan.inner is None:
        kinds = _FUNCTIONS + _COMPREHENSIONS
        scan.inner = [node for node in scan.moves if isinstance(node, kinds)]
    return any(_holds(node, value) for node in scan.inner)


def _own_names(code: ast.AST, module_id: str, wanted: set[str], walrus: bool) -> _Bound:
    """The names that a function, a lambda, a comprehension or a class makes its own.

    Those of a function inside it are not among them. An import is kept as such.
    ``walrus`` says that `:=` is in the file, so an expression can give a name too.
    """
    table: _Bound = {}
    outside: set[str] = set()  # declared `global` or `nonlocal`
    comprehension = isinstance(code, _COMPREHENSIONS)
    if comprehension:
        queue: list[ast.AST] = [item.target for item in code.generators]
    elif isinstance(code, ast.ClassDef):
        queue = list(code.body)
    else:
        body = code.body if isinstance(code.body, list) else [code.body]
        queue = [code.args, *body]
    for item in getattr(code, "type_params", ()):
        queue.append(item)
    for node in queue:  # grows while it is read
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            imports: _Bound = {}
            _bind_imports(imports, node, module_id)
            for name, what in imports.items():
                if name in wanted:
                    _bind(table, name, what)
            continue
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            outside.update(node.names)
            continue
        name = getattr(node, _NAMING.get(type(node), ""), None)
        if type(node) is ast.Name and type(node.ctx) is not ast.Load:
            name = node.id
        if name in wanted:
            _bind(table, name, _DEFINED)
        if isinstance(node, _DEFINITIONS + (ast.Lambda,)):
            continue
        if isinstance(node, _COMPREHENSIONS):
            for item in ast.walk(node):  # `:=` gives the name to the function
                if isinstance(item, ast.NamedExpr) and item.target.id in wanted:
                    _bind(table, item.target.id, _DEFINED)
            continue
        for item in ast.iter_child_nodes(node):
            if walrus or not isinstance(item, ast.expr) or type(item) in _TARGETS:
                queue.append(item)
    return {name: what for name, what in table.items() if name not in outside}


_TARGETS = {ast.Name, ast.Tuple, ast.List, ast.Starred}

# (name, line, what it is, whether the statement gives the value to another name)
Read = tuple[str, int, Any, bool]
IN_MODULE = "module"
IN_CLASS = "class"


class PythonFile:
    """Looks up names in one file, where the text alone does not tell enough."""

    def __init__(self, text: str, module_id: str) -> None:
        self._tree = ast.parse(text)
        self._module_id = module_id
        self._text = text

    @property
    def names(self) -> dict[str, Any]:
        """What ``_ValueUses`` records about the names of the module."""
        uses = _ValueUses(self._tree, self._module_id, self._text)
        uses.split_module()
        uses.note_globals()
        return uses.record({}).metadata

    def reads(self, wanted: set[str], lines: set[int]) -> list[Read]:
        """The names in ``wanted`` that are read on these lines and not local.

        A parameter or a variable of a function is not reported. What the name is:
        ``IN_MODULE``, ``IN_CLASS`` or, for an import inside a function, the tuple
        of ``_bind_imports``.
        """
        word = re.compile("|".join(rf"\b{re.escape(name)}\b" for name in wanted))
        order = sorted(lines)
        found: list[Read] = []
        # (node, names of the functions around, names of the class around, is it a
        # type, does the statement move the value, line of the f-string around)
        stack: list[tuple[Any, _Bound, _Bound, bool, bool, int]] = []
        stack.append((self._tree, {}, {}, False, False, 0))

        def report(name: str, line: int, at: tuple) -> None:
            _node, hidden, in_class, _kind, moved, _line = at
            if name in in_class:
                found.append((name, line, IN_CLASS, moved))
            what = hidden.get(name, IN_MODULE)
            if what is IN_MODULE or isinstance(what, tuple):
                found.append((name, line, what, moved))

        while stack:
            at = stack.pop()
            node, hidden, in_class, typed, moved, line = at
            if hasattr(node, "lineno") and not line:
                if not _on_lines(node, order):
                    continue
            if type(node) is ast.Name:
                if type(node.ctx) is ast.Load and node.id in wanted:
                    report(node.id, line or node.lineno, at)
                continue
            if type(node) is ast.Constant:
                if typed and isinstance(node.value, str):
                    for name in dict.fromkeys(word.findall(node.value)):
                        report(name, line or node.lineno, at)
                continue
            if type(node) is ast.Call:
                stack += [
                    (arg, hidden, in_class, typed, True, line)
                    for arg in (*node.args, *(item.value for item in node.keywords))
                ]
                stack.append((node.func, hidden, in_class, typed, moved, line))
                continue
            if type(node) is ast.JoinedStr:
                line = line or node.lineno  # Python 3.9 has wrong lines inside
            if isinstance(node, _GIVING):
                moved = True
            elif isinstance(node, ast.stmt):
                moved = False
            outside = (hidden, in_class, typed, moved, line)
            if isinstance(node, _DEFINITIONS + _COMPREHENSIONS + (ast.Lambda,)):
                own = _own_names(node, self._module_id, wanted, ":=" in self._text)
                if isinstance(node, ast.ClassDef):
                    inside = (hidden, own, False, False, line)
                else:
                    inside = ({**hidden, **own}, {}, False, moved, line)
                for name, value in ast.iter_fields(node):
                    items = value if isinstance(value, list) else [value]
                    scope = outside
                    if name in ("body", "elt", "key", "value", "generators"):
                        scope = inside
                    if name == "returns":
                        scope = (hidden, in_class, True, moved, line)
                    for i, item in enumerate(items):
                        if name == "generators":  # the first `in` is read outside
                            first = outside if i == 0 else inside
                            stack.append((item.iter, *first))
                            stack += [(part, *inside) for part in item.ifs]
                        elif isinstance(item, ast.AST):
                            stack.append((item, *scope))
                continue
            skipped = _only_written(node)
            for name, value in ast.iter_fields(node):
                items = value if isinstance(value, list) else [value]
                scope = outside
                if name == "annotation":
                    scope = (hidden, in_class, True, moved, line)
                for item in items:
                    if isinstance(item, ast.AST) and item is not skipped:
                        stack.append((item, *scope))
        return found


# Statements and expressions after which another name may hold what they read
_GIVING = (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Return, ast.NamedExpr)
_GIVING += (ast.Yield, ast.YieldFrom, ast.For, ast.AsyncFor, ast.With, ast.AsyncWith)
# Methods that change an object and give nothing back
_WRITES = {"append", "appendleft", "add", "insert", "extend", "extendleft", "update"}
_WRITES |= {"clear", "remove", "discard"}


def _on_lines(node: ast.AST, lines: list[int]) -> bool:
    """True when one of the sorted ``lines`` is in the code, decorators included."""
    first = node.lineno
    if isinstance(node, _DEFINITIONS) and node.decorator_list:
        first = min(first, node.decorator_list[0].lineno)
    i = bisect_left(lines, first)
    return i < len(lines) and lines[i] <= node.end_lineno


def _only_written(node: ast.AST) -> ast.AST | None:
    """The table in `T.append(x)`, `T["a"].append(x)` and `T[key] = x`.

    What is in the table is not read there.
    """
    adds = isinstance(node, ast.Attribute) and node.attr in _WRITES
    if not adds:
        if not isinstance(node, ast.Subscript) or type(node.ctx) is ast.Load:
            return None
    table = node.value
    while isinstance(table, ast.Subscript) and isinstance(table.slice, ast.Constant):
        table = table.value
    return node.value if isinstance(table, ast.Name) else None


class PythonParser(BaseParser):
    """Parse Python source files using AST."""

    indent_matters = True

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # STACK-102: (text, tree) of the last file parsed. The builder asks for the
    # import lines of the same file next; parsing it again would double the work.
    _parsed: tuple[str, ast.Module] | None = None
    # True once `getattr(self, name)` was seen: it can call any method
    _calls_by_name = False
    # STACK-103: collects the names that the file being parsed hands on
    _uses: _ValueUses | None = None

    def supported_extensions(self) -> list[str]:
        return [".py"]

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # VIBE-103: hooks for file-level dependencies and the runtime module hash
    def module_id(self, rel_path: Path, base_module: str = "") -> str:
        return _file_to_module_id(str(rel_path), base_module)

    def non_runtime_ranges(self, lines: list[str]) -> list[tuple[int, int]]:
        """Top-level import statements."""
        source = "\n".join(lines)
        if self._parsed and self._parsed[0] == source:
            tree = self._parsed[1]
        else:
            try:
                tree = ast.parse(source)
            except (SyntaxError, ValueError):
                return []
        return [
            (item.lineno, item.end_lineno or item.lineno)
            for item in tree.body
            if isinstance(item, (ast.Import, ast.ImportFrom))
        ]

    def parse_file(
        self, file_path: Path, base_module: str = "", rel_path: Path | None = None
    ) -> tuple[list[Node], list[Edge]]:
        """Parse a single Python file into nodes and edges."""
        nodes: list[Node] = []
        edges: list[Edge] = []
        self.failure = ""

        try:
            source = decode_source(file_path.read_bytes())
        except (UnicodeDecodeError, OSError):
            self.failure = "unreadable"
            return nodes, edges

        try:
            tree = ast.parse(source, filename=str(file_path))
        except (SyntaxError, ValueError):  # ValueError: a null byte, on 3.9-3.11
            self.failure = "syntax_error"
            return nodes, edges
        self._parsed = ("\n".join(source.splitlines()), tree)

        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # VIBE-102: ids, layer and domain come from the project-relative path
        # when the builder supplies one, so they are the same on every machine.
        # The layer and domain rules look for "/folder/", so a relative path
        # gets a leading slash and a top-level folder matches like a nested one.
        id_path = rel_path if rel_path is not None else file_path
        file_str = str(id_path)
        rule_path = file_str if id_path.is_absolute() else f"/{id_path.as_posix()}"
        module_id = _file_to_module_id(file_str, base_module)
        layer = _detect_layer(rule_path)
        domain = _detect_domain(rule_path)

        # Collect import targets for edge resolution
        import_map: dict[str, str] = {}  # alias -> full module path

        for node in _statements(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    name = alias.asname or alias.name.split(".")[-1]
                    import_map[name] = alias.name
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                # HC-AI | ticket: FDD-TOOL-CODEMAP
                # VIBE-103: `from .pricing import price` — resolve a relative
                # import against this module's package, so calls made through
                # it point at the real function.
                if node.level:
                    package = module_id.split(".")[: -node.level]
                    mod = ".".join(package + ([mod] if mod else []))
                for alias in node.names:
                    name = alias.asname or alias.name
                    import_map[name] = f"{mod}.{alias.name}" if mod else alias.name

        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # CM-S2-06: Extract __init__ type hints for attribute chain resolution
        init_type_maps: dict[str, dict[str, str]] = {}
        for item in ast.iter_child_nodes(tree):
            if isinstance(item, ast.ClassDef):
                class_id = f"{module_id}.{item.name}"
                attr_types = self._extract_init_type_hints(item, import_map)
                if attr_types:
                    init_type_maps[class_id] = attr_types

        # VIBE-103: names defined at the top of this module, to tell a
        # decorator that is project code from a built-in one
        local_names = {
            item.name for item in tree.body if isinstance(item, _DEFINITIONS)
        }

        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # STACK-103: `name = lambda x: ...` is a function like any other, unless
        # the name is also given something else
        self._uses = _ValueUses(tree, module_id, source)
        top_level, top_scan, lambdas = self._uses.split_module()
        for stmt, name in lambdas:
            func_node = self._lambda_node(
                stmt, name, module_id, file_str, layer, domain
            )
            nodes.append(func_node)
            edges.extend(
                self._extract_call_edges(
                    stmt.value, func_node.id, import_map, module_id
                )
            )

        # Parse top-level items
        for item in ast.iter_child_nodes(tree):
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                func_node = self._parse_function(
                    item, module_id, file_str, layer, domain
                )
                nodes.append(func_node)
                # Parse function body for calls
                func_edges = self._extract_call_edges(
                    item, func_node.id, import_map, module_id
                )
                edges.extend(func_edges)
                edges.extend(
                    self._decorator_edges(
                        item, func_node.id, import_map, module_id, local_names
                    )
                )

            elif isinstance(item, ast.ClassDef):
                class_node, method_nodes, class_edges = self._parse_class(
                    item, module_id, file_str, layer, domain, import_map
                )
                nodes.append(class_node)
                nodes.extend(method_nodes)
                edges.extend(class_edges)
                edges.extend(
                    self._class_level_edges(
                        item, class_node.id, import_map, module_id, local_names
                    )
                )

                # Inheritance edges
                for base in item.bases:
                    base_name = ast.unparse(base)
                    if base_name in import_map:
                        edges.append(
                            Edge(
                                source=class_node.id,
                                target=import_map[base_name],
                                edge_type=EdgeType.INHERITS,
                            )
                        )

        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # VIBE-103: calls made by top-level code (ITEMS = seed()) are no
        # node's calls, but the file depends on them. They are marked
        # ``module_level``; the builder turns them into dependencies of the file.
        for edge in self._extract_call_edges(
            top_level, module_id, import_map, module_id, scan=top_scan
        ):
            edge.metadata["module_level"] = id_path.as_posix()
            edges.append(edge)

        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # CM-S2-06: Resolve self.attr.method() chains using __init__ type hints
        self._resolve_attribute_chains(edges, init_type_maps, import_map)

        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # CM-S2-08: Extract FDD spec annotations from comments
        fdd_by_line = _extract_fdd_annotations(source)
        if fdd_by_line:
            for node_obj in nodes:
                fdd_id = _find_fdd_for_node(fdd_by_line, node_obj.line_start)
                if fdd_id:
                    node_obj.metadata["fdd"] = fdd_id

        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # CM-S3-04: Business flow comment annotations
        flows_by_line = _extract_flow_annotations(source)
        if flows_by_line:
            for node_obj in nodes:
                flows = _find_flows_for_node(flows_by_line, node_obj.line_start)
                if flows:
                    existing = node_obj.metadata.get("flows", [])
                    node_obj.metadata["flows"] = sorted(set(existing) | set(flows))

        # Import edges (module-level). VIBE-103: each one names the importing
        # file, so the builder can work out which file depends on which.
        import_file = id_path.as_posix()
        for alias_name, full_path in import_map.items():
            metadata = {"file": import_file}
            if alias_name != full_path.rpartition(".")[2]:
                metadata["as"] = alias_name  # STACK-102: `import tasks as t`
            edges.append(
                Edge(
                    source=module_id,
                    target=full_path,
                    edge_type=EdgeType.IMPORTS,
                    metadata=metadata,
                )
            )

        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # STACK-103: the builder takes these out again and keeps what it can link
        edges.extend(self._uses.edges(import_map))
        self._uses = None

        _add_body_hashes(nodes, source.splitlines())

        return nodes, edges

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def _lambda_node(
        self,
        stmt: ast.Assign | ast.AnnAssign,
        name: str,
        module_id: str,
        file_path: str,
        layer: LayerType,
        domain: str,
    ) -> Node:
        """The function that `name = lambda ...` makes."""
        return Node(
            id=f"{module_id}.{name}",
            name=name,
            node_type=NodeType.FUNCTION,
            layer=layer,
            module_domain=domain,
            file_path=file_path,
            line_start=stmt.lineno,
            line_end=stmt.end_lineno or stmt.lineno,
            params=_get_params(stmt.value),
        )

    def _parse_function(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        module_id: str,
        file_path: str,
        layer: LayerType,
        domain: str,
    ) -> Node:
        """Parse a top-level function."""
        func_id = f"{module_id}.{node.name}"
        decorators = _get_decorator_names(node)

        # Detect special types
        node_type = NodeType.FUNCTION
        metadata: dict = {}

        # FastAPI route detection
        route_decorators = {
            "get",
            "post",
            "put",
            "patch",
            "delete",
            "head",
            "options",
        }
        for dec_name in decorators:
            # router.get, router.post, etc.
            parts = dec_name.lower().split(".")
            if any(p in route_decorators for p in parts):
                node_type = NodeType.ROUTE
                metadata["http_method"] = next(
                    (p.upper() for p in parts if p in route_decorators), ""
                )
                # Extract path from decorator
                break

        # Celery task detection
        if any("task" in d.lower() or "shared_task" in d.lower() for d in decorators):
            node_type = NodeType.CELERY_TASK

        return Node(
            id=func_id,
            name=node.name,
            node_type=node_type,
            layer=layer,
            module_domain=domain,
            file_path=file_path,
            line_start=node.lineno,
            line_end=node.end_lineno or node.lineno,
            docstring=_get_docstring(node),
            decorators=decorators,
            params=_get_params(node),
            return_type=_get_return_type(node),
            metadata=metadata,
        )

    def _parse_class(
        self,
        node: ast.ClassDef,
        module_id: str,
        file_path: str,
        layer: LayerType,
        domain: str,
        import_map: dict[str, str],
    ) -> tuple[Node, list[Node], list[Edge]]:
        """Parse a class and its methods."""
        class_id = f"{module_id}.{node.name}"
        decorators = _get_decorator_names(node)

        # Detect if it's a model
        node_type = NodeType.CLASS
        bases = [ast.unparse(b) for b in node.bases]
        model_bases = {"TenantBase", "Base", "BaseModel", "SQLModel"}
        if any(b in model_bases for b in bases):
            node_type = NodeType.MODEL

        class_node = Node(
            id=class_id,
            name=node.name,
            node_type=node_type,
            layer=layer,
            module_domain=domain,
            file_path=file_path,
            line_start=node.lineno,
            line_end=node.end_lineno or node.lineno,
            docstring=_get_docstring(node),
            decorators=decorators,
        )
        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # STACK-102: a base class from a framework calls methods of this class
        if bases:
            class_node.metadata["bases"] = bases

        method_nodes: list[Node] = []
        edges: list[Edge] = []
        self._calls_by_name = False

        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # Skip dunder methods except __init__
                if item.name.startswith("__") and item.name != "__init__":
                    continue

                method_id = f"{class_id}.{item.name}"
                method_decorators = _get_decorator_names(item)

                method_node = Node(
                    id=method_id,
                    name=item.name,
                    node_type=NodeType.METHOD,
                    layer=layer,
                    module_domain=domain,
                    file_path=file_path,
                    line_start=item.lineno,
                    line_end=item.end_lineno or item.lineno,
                    docstring=_get_docstring(item),
                    decorators=method_decorators,
                    params=_get_params(item),
                    return_type=_get_return_type(item),
                    parent_class=class_id,
                )
                method_nodes.append(method_node)

                # Extract calls inside this method
                method_edges = self._extract_call_edges(
                    item, method_id, import_map, module_id, node
                )
                edges.extend(method_edges)

        if self._calls_by_name:
            class_node.metadata["calls_by_name"] = True
        return class_node, method_nodes, edges

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # VIBE-103: a decorator, and a statement in a class body, run with the
    # thing they belong to — they are dependencies of it.
    def _decorator_edges(
        self,
        item: ast.AST,
        owner_id: str,
        import_map: dict[str, str],
        module_id: str,
        local_names: set[str],
        within: ast.ClassDef | None = None,
    ) -> list[Edge]:
        """Edges for `@login_required` and `@route("/x")` on a function or class.

        Only decorators that come from an import or from this module are
        kept; `@staticmethod` and other built-ins are not dependencies.
        """
        calls: list[ast.stmt] = []
        for decorator in getattr(item, "decorator_list", []):
            call = decorator
            if not isinstance(decorator, ast.Call):
                call = ast.Call(func=decorator, args=[], keywords=[])
            root = ast.unparse(call.func).split(".")[0]
            if root in import_map or root in local_names:
                calls.append(ast.Expr(value=call))
        if not calls:
            return []
        holder = ast.Module(body=calls, type_ignores=[])
        return self._extract_call_edges(holder, owner_id, import_map, module_id, within)

    def _class_level_edges(
        self,
        item: ast.ClassDef,
        class_id: str,
        import_map: dict[str, str],
        module_id: str,
        local_names: set[str],
    ) -> list[Edge]:
        """Edges for the class's decorators, its body outside methods, and
        the decorators of its methods."""
        edges = self._decorator_edges(
            item, class_id, import_map, module_id, local_names
        )
        body = [stmt for stmt in item.body if not isinstance(stmt, _DEFINITIONS)]
        holder = ast.Module(body=body, type_ignores=[])
        edges += self._extract_call_edges(
            holder, class_id, import_map, module_id, item, body=True
        )
        for member in item.body:
            if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                edges += self._decorator_edges(
                    member,
                    f"{class_id}.{member.name}",
                    import_map,
                    module_id,
                    local_names,
                    item,
                )
        return edges

    def _extract_call_edges(
        self,
        func_node: ast.AST,
        caller_id: str,
        import_map: dict[str, str],
        module_id: str,
        within: ast.ClassDef | None = None,
        body: bool = False,
        scan: _Scan | None = None,
    ) -> list[Edge]:
        """Extract function/method calls from a function body.

        ``within`` is the class around it, ``body`` is True for the code of a class
        outside its methods. ``scan`` is given when the code was walked already.
        """
        edges: list[Edge] = []
        seen: set[str] = set()
        if scan is None:
            scan = _Scan(func_node)
            if self._uses:
                self._uses.add(caller_id, func_node, scan, within, body)

        for node in scan.calls:
            target: str = ""

            if isinstance(node.func, ast.Name):
                # Direct call: some_function()
                name = node.func.id
                target = import_map.get(name, f"{module_id}.{name}")
                if name == "getattr" and _is_dynamic(node):
                    self._calls_by_name = True

            elif isinstance(node.func, ast.Attribute):
                # Attribute call: self.repo.list(), service.create()
                full = _dotted(node.func) or ast.unparse(node.func)
                parts = full.split(".")

                # self.method() -> resolve within class
                if parts[0] == "self" and len(parts) >= 2:
                    # Record method — resolved later
                    target = f"self.{'.'.join(parts[1:])}"
                else:
                    # obj.method() — try to resolve obj via imports
                    obj_name = parts[0]
                    if obj_name in import_map:
                        target = f"{import_map[obj_name]}.{'.'.join(parts[1:])}"
                    else:
                        target = full

            if target and target not in seen:
                seen.add(target)
                scan.called.append((node.func, target))
                edge_type = EdgeType.CALLS
                # Detect instantiation: ClassName()
                if isinstance(node.func, ast.Name) and node.func.id[0].isupper():
                    edge_type = EdgeType.INSTANTIATES

                edges.append(Edge(source=caller_id, target=target, edge_type=edge_type))

        return edges

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # CM-S2-06: Extract __init__ type hints to build self.attr -> Type mapping
    def _extract_init_type_hints(
        self,
        class_node: ast.ClassDef,
        import_map: dict[str, str],
    ) -> dict[str, str]:
        """Extract type hints from __init__ to map self.attr -> resolved type.

        Parses patterns like:
            def __init__(self, repo: CustomerRepository):
                self.repo = repo
        Returns: {"repo": "app.modules.crm.repository.CustomerRepository"}
        """
        attr_types: dict[str, str] = {}

        # Find __init__ method
        init_method = None
        for item in class_node.body:
            if (
                isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                and item.name == "__init__"
            ):
                init_method = item
                break

        if not init_method:
            return attr_types

        # Step 1: Build param -> type annotation map from __init__ args
        param_types: dict[str, str] = {}
        for arg in init_method.args.args:
            if arg.arg == "self" or not arg.annotation:
                continue
            type_str = ast.unparse(arg.annotation)
            # Strip Optional[] wrapper
            if type_str.startswith("Optional[") and type_str.endswith("]"):
                type_str = type_str[9:-1]
            # Strip | None union
            if " | None" in type_str:
                type_str = type_str.replace(" | None", "")
            param_types[arg.arg] = type_str

        # Step 2: Find self.attr = param assignments in __init__ body
        for stmt in ast.walk(init_method):
            if not isinstance(stmt, ast.Assign):
                continue
            # Check for self.attr = value pattern
            for target in stmt.targets:
                if (
                    isinstance(target, ast.Attribute)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "self"
                ):
                    attr_name = target.attr
                    # Check if value is a parameter with a known type
                    if isinstance(stmt.value, ast.Name):
                        param_name = stmt.value.id
                        if param_name in param_types:
                            type_name = param_types[param_name]
                            # Resolve type via import_map
                            if type_name in import_map:
                                attr_types[attr_name] = import_map[type_name]
                            else:
                                attr_types[attr_name] = type_name

        # Step 3: Also check class-level type annotations
        for stmt in class_node.body:
            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                attr_name = stmt.target.id
                if attr_name not in attr_types and stmt.annotation:
                    type_str = ast.unparse(stmt.annotation)
                    if type_str.startswith("Optional[") and type_str.endswith("]"):
                        type_str = type_str[9:-1]
                    if " | None" in type_str:
                        type_str = type_str.replace(" | None", "")
                    if type_str in import_map:
                        attr_types[attr_name] = import_map[type_str]
                    else:
                        attr_types[attr_name] = type_str

        return attr_types

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # CM-S2-06: Resolve self.attr.method() chains using __init__ type hints
    def _resolve_attribute_chains(
        self,
        edges: list[Edge],
        init_type_maps: dict[str, dict[str, str]],
        import_map: dict[str, str],
    ) -> None:
        """Resolve self.attr.method() edges to actual class.method targets.

        Example: self.repo.list() in CustomerService
        → Lookup init_type_maps["CustomerService"]["repo"]
          = "app.modules.crm.repository.CustomerRepository"
        → Resolve to "app.modules.crm.repository.CustomerRepository.list"
        """
        for edge in edges:
            if not edge.target.startswith("self."):
                continue

            parts = edge.target.split(".")
            # self.method() — only 2 parts, handled by builder._resolve_self_references
            if len(parts) <= 2:
                continue

            # self.attr.method() — 3+ parts, need __init__ type resolution
            attr_name = parts[1]
            method_chain = ".".join(parts[2:])

            # Find which class this caller belongs to
            caller_class = self._find_caller_class(edge.source)
            if not caller_class:
                continue

            # Look up attr type from __init__ hints
            type_map = init_type_maps.get(caller_class, {})
            if attr_name not in type_map:
                continue

            resolved_type = type_map[attr_name]
            resolved_target = f"{resolved_type}.{method_chain}"

            # Update edge with resolved target
            edge.target = resolved_target
            edge.metadata["resolved_from"] = f"self.{attr_name}.{method_chain}"
            edge.metadata["resolved_via"] = "init_type_hint"

    @staticmethod
    def _find_caller_class(caller_id: str) -> str:
        """Extract the parent class ID from a method's fully qualified ID.

        e.g. "app.modules.crm.service.CustomerService.create"
        → "app.modules.crm.service.CustomerService"
        """
        parts = caller_id.rsplit(".", 1)
        if len(parts) < 2:
            return ""
        # The parent should be a class (starts with uppercase)
        parent = parts[0]
        class_name = parent.rsplit(".", 1)[-1]
        if class_name and class_name[0].isupper():
            return parent
        return ""
