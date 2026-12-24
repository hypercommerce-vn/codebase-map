# HC-AI | ticket: FDD-TOOL-CODEMAP
"""What the names in a Python file stand for, and where a function is handed on.

STACK-103: `Depends(get_db)`, `{"a": on_a}` and `load = cache(_load)` name a function
without calling it. ``_Scan`` walks a piece of code once and ``_ValueUses`` finds what
the names mean. ``PythonNames`` then looks for the function in the whole project.
"""

from __future__ import annotations

import ast
import builtins
import os
import sys
from bisect import bisect_right
from typing import Any, Iterator

from codebase_map.graph.models import Edge, EdgeType

_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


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
_STORES = {"setattr", "builtins", "heapq", "bisect", "operator", "functools"}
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
        # id of a value in ``values`` that is used on the spot -> what the builder has
        # to check: functions that are called with it, or "sort" for `rows.sort()`
        self.used: dict[int, tuple[ast.expr | str, ...]] = {}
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
        # Code inside runs when somebody runs the inner function. That is known only
        # for a lambda that is used on the spot itself. The innermost comes first.
        for inner in reversed(self.nested) if self.used else ():
            if inner is not root and isinstance(inner, _FUNCTIONS):
                self._check_inside(inner)

    def _check_inside(self, inner: ast.AST) -> None:
        used = self.used
        outer = used.get(id(inner))
        for item in ast.walk(inner):
            if item is not inner and id(item) in used:
                if outer is None:
                    del used[id(item)]
                else:
                    used[id(item)] += outer

    def _note_use(self, node: Any, is_root: bool) -> None:
        """Enter in ``used`` the values that ``node`` uses and does not pass on.

        A node is seen before what is inside it.
        """
        used = self.used
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in _TELLS:
                self._note_told(node.args, (func,))
            sort = isinstance(func, ast.Attribute) and func.attr == "sort"
            if sort or getattr(func, "id", "") in _SORTS:
                for item in node.keywords:
                    if item.arg == "key":
                        used[id(item.value)] = ("sort" if sort else func,)
            if id(node) in self._dropped:
                for item in (*node.args, *(k.value for k in node.keywords)):
                    used.setdefault(id(item), (func,))
        elif isinstance(node, ast.Expr):
            self._drop(node.value)
        elif isinstance(node, (ast.If, ast.While)):
            self._drop(node.test)
        elif isinstance(node, ast.Compare):
            self._note_told([node.left, *node.comparators], ())
        elif isinstance(node, ast.ExceptHandler):
            self._note_told([node.type], ())
        elif isinstance(node, ast.Lambda):
            # What `lambda: save()` calls runs when the lambda does
            for item in () if is_root else ast.walk(node.body):
                if isinstance(item, ast.Call):
                    self._pass_on([item.func])
                    used[id(item.func)] = ()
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

    def _note_told(self, values: list[Any], check: tuple[ast.expr, ...]) -> None:
        """`isinstance(x, (Order, Cart))`, `x in (save, load)`"""
        for item in values:
            if isinstance(item, (ast.Tuple, ast.List, ast.Set)):
                self._note_told(item.elts, check)
            else:
                self.used[id(item)] = check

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
                self.used.update((id(item), (node.func,)) for item in values)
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
        package, if ``target`` is not in the project, and ``["sort", 0]`` the method
        of a list, if the project has no `sort`. The builder knows (``keeps``).
        """
        found: list[Any] = []
        for func in piece[2].used.get(id(value), (None,)):
            user = self._called(func, piece)
            if user is None or (found and user and user != found):
                return None  # the builder is given one thing to check
            found = found or user
        return found

    def _called(self, func: Any, piece: _Piece) -> list[Any] | None:
        scan = piece[2]
        if func is None or func == "sort":
            return func and [func, 0]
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
        # id of a statement -> see ``_name_given``, and the ids of what it wraps
        names: dict[int, tuple[str, set[int]]] = {}
        given = [stmt for stmt in scan.assignments if body and stmt.value]
        given.sort(key=lambda stmt: _start(stmt.value))
        starts = [_start(stmt.value) for stmt in given]
        for value, meaning in known:
            i = bisect_right(starts, _start(value)) if body else 0
            stmt = given[i - 1] if i and _holds(given[i - 1].value, value) else None
            if stmt and id(stmt) not in names:
                name = self._name_given(stmt, within)
                wrapped = {id(item) for item in _wrapped(stmt.value)} if name else set()
                names[id(stmt)] = name, wrapped
            (name, wrapped), how = names.get(id(stmt), ("", set())), ""
            if name:  # `run = save`, `run = cache(save)`, `run = [save]`
                how = "same" if stmt.value is value else "inside"
                if how == "inside" and id(value) in wrapped:
                    how = "call"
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
