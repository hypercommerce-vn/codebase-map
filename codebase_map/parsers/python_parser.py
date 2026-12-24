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
from bisect import bisect_right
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
_ONE_VALUE = (ast.Return, ast.Yield, ast.Assign, ast.AnnAssign, ast.NamedExpr)
_VALUE_FIELDS: dict[type, tuple[str, ...]] = {
    **dict.fromkeys((ast.List, ast.Tuple, ast.Set), ("elts",)),
    **dict.fromkeys((ast.ListComp, ast.SetComp, ast.GeneratorExp), ("elt",)),
    **dict.fromkeys((*_ONE_VALUE, ast.DictComp), ("value",)),
    ast.Dict: ("values",),
    ast.Lambda: ("body",),
    ast.arguments: ("defaults", "kw_defaults"),
}
# Statements and patterns that give a name a value, with the field of the name.
# Python 3.9 does not have those that are looked up by name.
_NAMING = dict.fromkeys((*_DEFINITIONS, ast.ExceptHandler), "name")
_NAMING[ast.arg] = "arg"
for _kind in ("MatchAs", "MatchStar", "TypeVar", "ParamSpec", "TypeVarTuple"):
    _NAMING[getattr(ast, _kind, ast.ClassDef)] = "name"
_NAMING[getattr(ast, "MatchMapping", ast.ClassDef)] = (
    "rest" if hasattr(ast, "MatchMapping") else "name"
)
# Calls whose arguments are types
_TYPE_CALLS = {"NamedTuple", "NewType", "ParamSpec", "TypeAliasType", "TypeVar"}
_TYPE_CALLS |= {"TypedDict", "assert_type"}

# The calls that use a function on the spot: see ``_Scan._note_use``. This list is
# closed. What is not in it keeps its warning, so add only what cannot store or
# pass on the function it is given.
# Built-in functions that only say something about a value
_TELLS = {"isinstance", "issubclass", "len", "bool", "str", "repr", "callable"}
_TELLS |= {"hasattr", "id", "hash", "print"}
_SORTS = {"sorted", "min", "max"}  # with `key=save`
_INJECTS = {"Depends", "Security"}  # FastAPI calls the function for a parameter
# `setattr(bus, "on_a", save)`, `heapq.heappush(jobs, save)`: functions that are not
# of the project and yet put what they are given into an object that may be
_STORES = {"setattr", "heapq", "bisect", "operator", "functools"}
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


# HC-AI | ticket: FDD-TOOL-CODEMAP
class _Scan:
    """What one walk over a piece of code finds."""

    __slots__ = ("calls", "called", "values", "assignments", "bound", "imports")
    __slots__ += ("receiver", "attributes", "nested", "used", "_dropped")

    def __init__(self, root: ast.AST, decorators: bool = False) -> None:
        self.calls: list[ast.Call] = []
        self.called: list[tuple[ast.expr, str]] = []  # (what, target of the edge)
        self.values: list[ast.expr] = []  # names handed on, `save` or `api.save`
        self.assignments: list[ast.stmt] = []
        self.nested: list[ast.AST] = []  # functions and comprehensions inside
        # id of a value in ``values`` that is used on the spot -> the function that
        # is called with it, None when there is nothing to check
        self.used: dict[int, ast.expr | None] = {}
        self._dropped: set[int] = set()  # calls whose result nobody gets
        self.imports: list[ast.Import | ast.ImportFrom] = []
        # Names given a value anywhere inside. Those of a nested function, a lambda
        # or a comprehension are not kept apart: such a name is not followed.
        self.bound: _Bound = {}
        self.receiver = _receiver(root)  # `self`, unless that is given another value
        self.attributes: set[str] = set()  # given a value: `self.save = x`
        types: set[int] = set()  # lists and tuples that hold types
        if decorators:
            for stmt in root.body:
                self._note_injected(stmt.value, True)
        queue: list[ast.AST] = [root]
        for node in queue:  # grows while it is read
            kind = type(node)
            if kind in _USES and not (decorators and kind is ast.Expr):
                self._note_use(node, node is root)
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
                continue
            if kind in _NESTED:
                self.nested.append(node)
            if kind in _NAMING and node is not root:
                name = getattr(node, _NAMING[kind])
                if name:
                    _bind(self.bound, name, id(node))
            for name in node._fields:
                value = getattr(node, name, None)
                if type(value) is list:
                    queue.extend([v for v in value if isinstance(v, ast.AST)])
                elif name != "ctx" and isinstance(value, ast.AST):
                    queue.append(value)
        if self.bound.get(self.receiver) is _UNSURE:
            self.receiver = ""

    def _note_use(self, node: Any, is_root: bool) -> None:
        """Enter in ``used`` the values that ``node`` uses and does not pass on.

        A node is seen before what is inside it.
        """
        used = self.used
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in _TELLS:
                self._note_told(node.args, func)
            sort = isinstance(func, ast.Attribute) and func.attr == "sort"
            if sort or getattr(func, "id", "") in _SORTS:
                for item in node.keywords:
                    if item.arg == "key":
                        used[id(item.value)] = None if sort else func
            if id(node) in self._dropped:
                for item in (*node.args, *(k.value for k in node.keywords)):
                    used.setdefault(id(item), func)
        elif isinstance(node, ast.Expr):
            self._drop(node.value)
        elif isinstance(node, (ast.If, ast.While)):
            self._drop(node.test)
        elif isinstance(node, ast.Compare):
            self._note_told([node.left, *node.comparators], None)
        elif isinstance(node, ast.ExceptHandler):
            self._note_told([node.type], None)
        elif isinstance(node, ast.Lambda):
            # What `lambda: save()` calls runs when the lambda does
            for item in () if is_root else ast.walk(node.body):
                if isinstance(item, ast.Call):
                    self._pass_on([item.func])
                    used.pop(id(item.func), None)
                    if id(node) in used:
                        used[id(item.func)] = used[id(node)]
        elif isinstance(node, ast.arguments):
            for item in (*node.defaults, *node.kw_defaults):
                if isinstance(item, ast.Call) and _last_word(item.func) in _INJECTS:
                    self._note_injected(item, False)
        elif isinstance(node, ast.arg):
            if isinstance(node.annotation, ast.Subscript):
                self._note_injected(node.annotation, False)
        else:
            for item in node.decorator_list:
                self._note_injected(item, True)

    def _drop(self, node: ast.AST) -> None:
        """The value of this expression is at most tested."""
        if isinstance(node, ast.Call):
            self._dropped.add(id(node))
        elif isinstance(node, ast.Await):
            self._drop(node.value)
        elif isinstance(node, ast.UnaryOp):
            self._drop(node.operand)
        elif isinstance(node, ast.BoolOp):
            for item in node.values:
                self._drop(item)

    def _note_told(self, values: list[Any], func: ast.expr | None) -> None:
        """`isinstance(x, (Order, Cart))`, `x in (save, load)`"""
        for item in values:
            if isinstance(item, (ast.Tuple, ast.List, ast.Set)):
                self._note_told(item.elts, func)
            else:
                self.used[id(item)] = func

    def _note_injected(self, node: ast.AST | None, decorator: bool) -> None:
        """`Depends(get_db)` in a parameter or a decorator."""
        if isinstance(node, ast.Subscript):
            self._note_injected(node.slice, decorator)
        elif isinstance(node, (ast.Tuple, ast.List)):
            for item in node.elts:
                self._note_injected(item, decorator)
        elif isinstance(node, ast.Call):
            values = [*node.args, *(item.value for item in node.keywords)]
            if _last_word(node.func) in _INJECTS:
                self.used.update((id(item), node.func) for item in values)
            elif decorator:
                for item in values:
                    self._note_injected(item, True)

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


_NESTED = {*_FUNCTIONS, *_COMPREHENSIONS}
_USES = {ast.Call, ast.Expr, ast.If, ast.While, ast.Compare, ast.ExceptHandler}
_USES |= {ast.Lambda, ast.arguments, ast.arg}
_USES |= {ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef}


def _last_word(func: ast.AST) -> str:
    return getattr(func, "attr", None) or getattr(func, "id", "")


def _arguments(call: ast.Call, types: set[int]) -> list[ast.expr]:
    """What a call is given, without the types in `cast(Order, x)`."""
    name = _last_word(call.func)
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
    keeps the edges that lead to a function of the project (``PythonNames``).
    """

    def __init__(self, tree: ast.Module, module_id: str, source: str) -> None:
        self._tree = tree
        self._module_id = module_id
        self._source = source
        self._lines = [] if source.isascii() else source.splitlines()
        self._pieces: list[_Piece] = []
        self._module: _Bound = {}
        self._classes: dict[str, _Bound] = {}
        self._attributes: dict[str, set[str]] = {}  # class -> set on its objects
        self._bodies: set[int] = set()  # pieces that are a module or class body
        # `Class.name` or `name` of what one assignment makes of a function
        self._made: set[str] = set()
        self._stars: list[tuple[str, bool, int]] = []  # modules of `import *`
        star = 0
        for item in tree.body:
            if isinstance(item, (ast.Import, ast.ImportFrom)):
                self._note_star(item)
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

    def _note_star(self, node: ast.Import | ast.ImportFrom) -> None:
        if node.names[0].name == "*":
            table: _Bound = {}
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
                self._note_star(node)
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
                values = _Scan(outside)
                values.used = scan.used
                self._pieces.append((owner_id, outside, values, within))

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
                if any(_holds(node, value) for node in scan.nested):
                    return None  # does not see the names of the class
                what = self._class_names(within)[name]
                return self._target(what, f"{within.name}.{name}")
            if _start(value) < _start(code.body[0]):
                return None  # in the header, which is read with the class
        return self._target(in_module, name)

    def _target(self, what: Any, name: str) -> tuple[str, bool, int] | None:
        if isinstance(what, tuple):
            return what
        if what == _DEFINED or (what is not _UNSURE and name in self._made):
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

    def _user(self, value: ast.AST, piece: _Piece) -> list[Any] | None:
        """What uses a value on the spot, None when it may go on from there.

        ``[]`` is sure. ``[target, known]`` is a function or class of another
        package, if ``target`` is not in the project, which the builder knows.
        """
        scan = piece[2]
        if id(value) not in scan.used:
            return None
        func = scan.used[id(value)]
        if func is None:
            return []
        meaning = self._resolve(func, piece)
        if meaning:
            target, exact, known = meaning
            # `bus` in `from ext import bus` is an object: `bus.on(save)` keeps it
            if exact or target.count(".") != known:
                return None
            return None if target.split(".")[0] in _STORES else [target, known]
        name = getattr(func, "id", "")
        if name in scan.bound or name in self._module or self._stars:
            return None
        return [] if name in _BUILTINS and name not in _STORES else None

    def _exports(self) -> list[str] | None:
        """The names in ``__all__``, None when they are not simply listed."""
        at = self._module.get("__all__")
        for stmt in self._tree.body:
            if isinstance(stmt, ast.Assign) and id(stmt.targets[0]) == at:
                items = getattr(stmt.value, "elts", [None])
                names = [getattr(item, "value", None) for item in items]
                if "__all__." not in self._source and all(
                    isinstance(name, str) for name in names
                ):
                    return names
        return None

    # ── the result ───────────────────────────────────────────────────
    def edges(self, import_map: dict[str, str]) -> list[Edge]:
        """The edges, and one record of what the names of the file stand for."""
        # A name that a function declares `global` may be given a value there
        for node in _statements(self._tree) if "global " in self._source else ():
            if isinstance(node, ast.Global):
                self._module.update(dict.fromkeys(node.names, _UNSURE))
        found: list[Edge] = []
        # Bodies first, for they tell which names are given a function

        def order(piece: _Piece) -> tuple[bool, bool]:
            return id(piece[2]) not in self._bodies, piece[3] is not None

        for piece in sorted(self._pieces, key=order):
            found += self._edges_of(piece)
        return [*found, self.record(import_map)]

    def _edges_of(self, piece: _Piece) -> list[Edge]:
        owner_id, _code, scan, within = piece
        body = id(scan) in self._bodies
        resolved = [(value, self._resolve(value, piece)) for value in scan.values]
        known = [
            (value, meaning)
            for value, meaning in resolved
            if meaning and (meaning[1] or meaning[0].split(".")[0] not in STDLIB)
        ]
        if not known:
            return []
        found: dict[tuple, Edge] = {}
        names: dict[int, str] = {}  # id of a statement -> see ``_name_given``
        given = [stmt for stmt in scan.assignments if body and stmt.value]
        given.sort(key=lambda stmt: _start(stmt.value))
        starts = [_start(stmt.value) for stmt in given]
        for value, meaning in known:
            i = bisect_right(starts, _start(value)) if body else 0
            stmt = given[i - 1] if i and _holds(given[i - 1].value, value) else None
            if stmt and id(stmt) not in names:
                names[id(stmt)] = self._name_given(stmt, within)
            name, how = names.get(id(stmt), ""), ""
            if name:  # `run = save`, `run = cache(save)`, `run = [save]`
                how = "same" if stmt.value is value else "inside"
                if any(item is value for item in _wrapped(stmt.value)):
                    how = "call" if how == "inside" else how
            key = (meaning, id(stmt), how)
            if key not in found:
                metadata: dict[str, Any] = {"via": "value", "is": list(meaning[1:])}
                metadata["at"] = []
                if body and not within:
                    metadata["module"] = True
                if name:
                    metadata.update({"as": name, "how": how})
                found[key] = Edge(owner_id, meaning[0], EdgeType.CALLS, metadata)
            place = [*self._place(value), self._user(value, piece)]
            found[key].metadata["at"].append(place)
        return list(found.values())

    def _name_given(self, stmt: ast.stmt, within: ast.ClassDef | None) -> str:
        """The name that gets its value from this statement and nowhere else."""
        targets = _targets(stmt)
        if len(targets) != 1 or not isinstance(targets[0], ast.Name):
            return ""
        name = targets[0].id
        table = self._class_names(within) if within else self._module
        if table.get(name) != id(targets[0]):
            return ""
        if within and name in self._set_on(within):
            return ""
        full = f"{within.name}.{name}" if within else name
        self._made.add(full)
        return full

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
        given a value. ``stars``: modules of `import *`. ``exports``: what one takes
        from this file, None for every name.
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
                    if within and f"{within.name}.{rest}" in self._made:
                        if root != scan.receiver:
                            hidden.append([owner_id, target])
                    continue
                imported = import_map.get(root)
                if not imported and not {root, written} & self._made:
                    continue
                meaning = self._meaning(root, func, piece)
                if not meaning or (imported and meaning[0] != imported):
                    hidden.append([owner_id, target])
        names: dict[str, list[Any]] = {}
        variables: list[str] = []
        for name, what in self._module.items():
            if isinstance(what, tuple):
                names[name] = list(what)
            elif what != _DEFINED:
                variables.append(name)
        metadata = {"via": "names", "imports": names, "unsure": unsure}
        metadata.update(hidden=hidden, inner=inner, variables=variables)
        metadata["exports"] = self._exports()
        metadata["stars"] = [list(item) for item in self._stars]
        return Edge(self._module_id, "", EdgeType.CALLS, metadata)


def _targets(stmt: Any) -> list[ast.expr]:
    return stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]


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
        scan = _Scan(holder, decorators=True)
        if self._uses:
            self._uses.add(owner_id, holder, scan, within)
        return self._extract_call_edges(
            holder, owner_id, import_map, module_id, within, scan=scan
        )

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
