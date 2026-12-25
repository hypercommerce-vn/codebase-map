# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-102: the answer to "what is affected if I change this?".

There are three answers, because "nothing found" has two meanings:

* ``affected``: the graph shows what uses the function;
* ``none_found``: every file was searched and nothing uses it, names it or is
  known to call it from outside;
* ``unknown``: CBM has no user to show and a reason to doubt that there is none.

``none_found`` is the only one that reads as "go ahead", so it has to be earned:
every rule below that is in doubt answers ``unknown``. The CLI and the MCP
server both print what this module returns.
"""

from __future__ import annotations

import difflib
import posixpath
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional

from codebase_map.graph.mentions import (
    MAX_PLACES,
    TOO_LARGE,
    UNREADABLE,
    is_beside,
    is_test,
)
from codebase_map.graph.models import Edge, EdgeType, Graph, Node, NodeType

AFFECTED = "affected"
NONE_FOUND = "none_found"
UNKNOWN = "unknown"

_MAX_SUGGESTIONS = 5

# Decorators that change how a function runs but do not hand it to a caller.
# Any other decorator may register it: a route, a command, a task, a fixture.
_PLAIN_DECORATORS = {
    "abstractmethod",
    "asynccontextmanager",
    "cache",
    "cached_property",
    "classmethod",
    "contextmanager",
    "dataclass",
    "deleter",
    "final",
    "getter",
    "lru_cache",
    "overload",
    "override",
    "property",
    "runtime_checkable",
    "setter",
    "staticmethod",
    "total_ordering",
    "unique",
    "wraps",
}
# Base classes that never call a method the subclass adds
_PLAIN_BASES = {
    "ABC",
    "Enum",
    "Flag",
    "Generic",
    "IntEnum",
    "IntFlag",
    "NamedTuple",
    "Object",
    "StrEnum",
    "TypedDict",
    "dict",
    "int",
    "list",
    "object",
    "set",
    "str",
    "tuple",
}
# HC-AI | ticket: FDD-TOOL-CODEMAP
# Files whose functions a framework or a host calls by where they are: Next.js
# (app router, middleware), SvelteKit, configuration files, AWS Lambda, Alembic
_ENTRY_FILES = re.compile(
    r"(?:^|/)app/(?:.*/)?(?:route|page|layout|template|loading|error|not-found"
    r"|default|global-error|sitemap|robots|manifest|(?:opengraph|twitter)-image"
    r"|(?:apple-)?icon)\.[jt]sx?$"
    r"|(?:^|/)(?:middleware|proxy|instrumentation(?:-client)?|hooks\.(?:server|client))"
    r"\.[jt]s$"
    r"|(?:^|/)pages/api/|(?:^|/)\+[\w.@()-]+\.[jt]s$|\.config\.[cm]?[jt]s$"
    r"|(?:^|/)(?:lambda_function|conftest|wsgi|asgi)\.py$"
    r"|(?:^|/)(?:management/commands|migrations|alembic/versions)/"
)
# Names a framework or a host looks for in any file
_ENTRY_NAMES = re.compile(
    r"(?:lambda_|cloud_)?handler|generate(?:Metadata|Viewport|StaticParams|Sitemaps"
    r"|ImageMetadata)|get(?:ServerSide|Static|Initial)Props|getStaticPaths"
    r"|loader|action|clientLoader|clientAction|shouldRevalidate|load|scheduled"
    r"|on(?:Request\w*|Open|Edit|Install|FormSubmit)|do(?:Get|Post)"
    r"|create_app|pytest_\w+|globalSetup|globalTeardown"
)
# Python calls these by itself: `__getattr__` of a module, `_missing_` of an enum
_SPECIAL_NAME = re.compile(r"__\w+__|_[^\W_]\w*_")
# JavaScript calls these methods of an object by itself: `${x}`, for..of, await
_SPECIAL_METHODS = ("constructor", "next", "return", "then", "toJSON", "toString")
_SPECIAL_METHODS += ("valueOf",)
# `Protocol` of typing, or of a module that stands in for it. The one of asyncio
# is an ordinary base class, whose methods the event loop calls.
_TYPING = re.compile(r"(?:.*[._])?(?:typing\w*|compat|ty?|te|tp)\.Protocol")


@dataclass
class Reason:
    """Why an answer is ``unknown``, or why more may be affected."""

    code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


@dataclass
class NodeImpact:
    """The answer for one function."""

    node: Node
    status: str
    affected: list[str]  # ids, as ``QueryEngine.impact`` returns them
    module_level: list[str]  # files whose top-level code uses it
    mentions: dict[str, Any]  # {"total": n, "at": [...]}: named, not linked
    reasons: list[Reason]
    # what calls the method this one overrides, or an override of it
    through_family: list[str] = field(default_factory=list)
    # affected functions that may have users of their own CBM does not list:
    # named at places without a link, or called by a framework
    open_ends: list[dict[str, Any]] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.affected) + len(self.module_level)

    @property
    def may_be_incomplete(self) -> bool:
        """True when CBM knows of a place that could add to ``affected``."""
        return self.status != NONE_FOUND and bool(
            self.status == UNKNOWN
            or self.mentions["total"]
            or self.through_family
            or self.open_ends
            or self.reasons
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.node.id,
            "name": self.node.name,
            "type": self.node.node_type.value,
            "file": _posix(self.node.file_path),
            "line": self.node.line_start,
            "status": self.status,
            "affected": self.affected,
            "module_level": self.module_level,
            "may_be_incomplete": self.may_be_incomplete,
            "mentions": self.mentions,
            "through_family": self.through_family,
            "open_ends": self.open_ends,
            "reasons": [reason.to_dict() for reason in self.reasons],
        }


@dataclass
class ImpactReport:
    """The answer for what the user typed, which may name several functions."""

    query: str
    depth: int
    status: str
    matches: list[NodeImpact]
    approximate: bool = False  # nothing has that exact name; one is close
    reasons: list[Reason] = field(default_factory=list)
    suggestions: list[dict[str, str]] = field(default_factory=list)
    unread: Optional[dict[str, Any]] = None  # None: the map does not say

    @property
    def count(self) -> int:
        """How many places are affected, over all matches."""
        ids = {i for match in self.matches for i in match.affected}
        return len(ids) + len({f for m in self.matches for f in m.module_level})

    @property
    def may_be_incomplete(self) -> bool:
        """True when the count must not be read as "this is all"."""
        return any(match.may_be_incomplete for match in self.matches)

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "depth": self.depth,
            "status": self.status,
            "may_be_incomplete": self.may_be_incomplete,
            "approximate": self.approximate,
            "matches": [match.to_dict() for match in self.matches],
            "reasons": [reason.to_dict() for reason in self.reasons],
            "suggestions": self.suggestions,
            "unread": self.unread,
        }

    def to_text(self) -> str:
        lines = [self._headline()]
        if self.approximate:
            lines.append(
                f"Nothing is named exactly '{self.query}'. This is about "
                f"'{self.matches[0].node.name}', the only close name."
            )
        for reason in self.reasons:
            lines.append(f"  - {reason.message}")
        shown: list[dict[str, Any]] = []  # mentions that were listed already
        for match in self.matches:
            lines += ["", *_match_text(match, len(self.matches) > 1, shown)]
        if self.suggestions:
            lines += ["", "Close names:"]
            lines += [f"  {s['name']}  ({s['file']})" for s in self.suggestions]
        return "\n".join(lines)

    def _headline(self) -> str:
        if self.status == AFFECTED:
            verb = "depends" if self.count == 1 else "depend"
            text = f"[AFFECTED] {_places(self.count)} {verb} on"
        elif self.status == NONE_FOUND:
            text = "[NONE FOUND] No caller seen for"
        else:
            text = "[UNKNOWN] CBM cannot tell what depends on"
        several = ""
        if len(self.matches) > 1:
            several = f" ({len(self.matches)} functions have this name)"
        return f"{text} '{self.query}'{several}"


def _match_text(
    match: NodeImpact, with_status: bool, shown: list[dict[str, Any]]
) -> list[str]:
    node = match.node
    where = f"{_posix(node.file_path)}:{node.line_start}"
    label = f"  {match.status.replace('_', ' ')}" if with_status else ""
    lines = [f"=== {node.id} ({where}){label} ==="]
    if match.affected or match.module_level:
        lines += [f"  !! {item}" for item in match.affected]
        lines += [
            f"  !! {path} (code outside functions)" for path in match.module_level
        ]
    with_places = ("mentioned", "overrides")
    doubts = [f"  - {r.message}" for r in match.reasons if r.code not in with_places]
    if doubts and match.status == AFFECTED:
        lines.append("  There may be more that CBM does not see:")
    lines += doubts
    if match.mentions["total"]:
        if match.status == AFFECTED:
            lines.append(
                f"  The list may be incomplete. '{node.name}' is also used at these "
                "places, and CBM cannot tell what they lead to:"
            )
        else:
            named = [r.message for r in match.reasons if r.code == "mentioned"]
            lines += [f"  - {message}" for message in named]
        if match.mentions in shown:
            lines.append("  ?? the places listed above")
        else:
            lines += [f"  ?? {place}" for place in match.mentions["at"]]
            rest = match.mentions["total"] - len(match.mentions["at"])
            if rest > 0:
                lines.append(f"  ?? ... and {rest} more")
        shown.append(match.mentions)
    if match.through_family:
        lines.append(f"  - {_family_message(node)}")
        lines += [f"  ?? {item}" for item in match.through_family[:MAX_PLACES]]
        rest = len(match.through_family) - MAX_PLACES
        if rest > 0:
            lines.append(f"  ?? ... and {rest} more")
    if match.open_ends:
        lines.append(
            "  The list may go on. More may depend on these functions in it, because "
            "a framework calls them or their name is used where CBM could not link it:"
        )
        for end in match.open_ends[:MAX_PLACES]:
            where = ["a framework may call it"] if end["from_outside"] else []
            lines.append(f"  ?? {end['id']}: {', '.join([*where, *end['at'][:2]])}")
        rest = len(match.open_ends) - MAX_PLACES
        if rest > 0:
            lines.append(f"  ?? ... and {rest} more")
    if match.status == NONE_FOUND:
        lines.append(
            "  CBM did not recognise any use of this function. It cannot see a name "
            "that is put together at run time, a use from another project, or one in "
            "a file the config excludes."
        )
    return lines


def _family_message(node: Node) -> str:
    return (
        f"A class this one is built on, or one built on it, has its own "
        f"'{node.name}'. A call to that one may run this one. It is called here:"
    )


class ImpactAnalyzer:
    """Answers impact questions for one graph."""

    def __init__(self, graph: Graph) -> None:
        self.graph = graph
        self._users: dict[str, set[str]] = {}
        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # functions that some code surely calls; the others are only handed on
        self._called: set[str] = set()
        for edge in graph.edges:
            self._users.setdefault(edge.target, set()).add(edge.source)
            if edge.source != edge.target and not self._only_hands_on(edge):
                self._called.add(edge.target)
        files = graph.metadata.get("files")
        self._files: dict[str, dict[str, Any]] = (
            files if isinstance(files, dict) else {}
        )
        self._module_users: dict[str, set[str]] = {}
        for path, info in self._files.items():
            for target in info.get("calls", ()):
                self._module_users.setdefault(target, set()).add(path)
            self._called.update({*info.get("calls", ())} - {*info.get("handed", ())})
        self._mentions = graph.metadata.get("mentions")
        self._unread = graph.metadata.get("unread")
        self._names = {node.name for node in graph.nodes.values()}
        self._link_classes()

    # ── the answer ───────────────────────────────────────────────────
    def report(self, query: str, depth: int = 3) -> ImpactReport:
        depth = max(depth, 1)
        nodes, approximate = self._find(query)
        unread = self._unread_summary()
        if not nodes:
            return ImpactReport(
                query=query,
                depth=depth,
                status=UNKNOWN,
                matches=[],
                reasons=self._not_in_map(query, unread),
                suggestions=self._suggest(query),
                unread=unread,
            )
        matches = [self._node_impact(node, depth) for node in nodes]
        states = {match.status for match in matches}
        reasons: list[Reason] = []
        status = next(s for s in (AFFECTED, UNKNOWN, NONE_FOUND) if s in states)
        if approximate and status == NONE_FOUND:
            # The name that was asked for may be in code CBM did not map
            status = UNKNOWN
            message = f"Ask again with the exact name to check '{nodes[0].name}'."
            reasons.append(Reason("not_exact", message))
        return ImpactReport(
            query=query,
            depth=depth,
            status=status,
            matches=matches,
            approximate=approximate,
            reasons=reasons,
            unread=unread,
        )

    def _node_impact(self, node: Node, depth: int) -> NodeImpact:
        affected, module_level = self._affected(node, depth)
        mentions = self._mentions_of(node)
        through = self._through_family(node, {*affected, *module_level})
        reasons: list[Reason] = []
        status = AFFECTED
        if not affected and not module_level:
            reasons = self._doubts(node, mentions)
            if through:
                reasons.append(Reason("overrides", _family_message(node)))
            status = UNKNOWN if reasons else NONE_FOUND
        elif not self._is_called(node):
            reasons = self._doubts(node, mentions)
        ends = []
        for item in affected:
            user = self.graph.nodes.get(item)
            if user is not None and user.name != node.name:
                found = self._mentions_of(user)
                outside = self._has_outside_caller(user)
                if found["total"] or outside:
                    ends.append({"id": item, "from_outside": outside, **found})
        return NodeImpact(
            node, status, affected, module_level, mentions, reasons, through, ends
        )

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # `rows.map(save)` shows one user of `save`. It does not show that there are no
    # others, no more than when nothing at all is found: a framework may still call
    # it, or code that loads the whole file.
    def _only_hands_on(self, edge: Edge) -> bool:
        if "handed" in edge.metadata:
            return True
        source = self.graph.nodes.get(edge.source)
        # a function that is written in the call of a wrapper
        in_wrapper = source is not None and "wrapped" in source.metadata
        return in_wrapper and edge.metadata.get("via") == "nested"

    def _is_called(self, node: Node) -> bool:
        return bool(self._starts(node) & self._called)

    @staticmethod
    def _starts(node: Node) -> set[str]:
        if node.name in ("__init__", "constructor") and node.parent_class:
            return {node.id, node.parent_class}  # it runs where the class is created
        return {node.id}

    def _affected(self, node: Node, depth: int) -> tuple[list[str], list[str]]:
        """Ids of what uses ``node`` up to ``depth`` steps away, and the files
        whose top-level code does."""
        start = self._starts(node)
        seen = set(start)
        files: set[str] = set()
        frontier = start
        for _ in range(depth):
            following: set[str] = set()
            for item in frontier:
                following |= self._users.get(item, set())
                files |= self._module_users.get(item, set())
            frontier = following - seen
            seen |= frontier
            if not frontier:
                break
        return sorted(seen - start), sorted(files)

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # ── classes built on each other ──────────────────────────────────
    def _link_classes(self) -> None:
        """Find the base classes of every class, and what is built on it."""
        kinds = (NodeType.CLASS, NodeType.MODEL)
        self._classes: dict[str, list[Node]] = {}
        for node in self.graph.nodes.values():
            if "bases" in node.metadata or node.node_type in kinds:
                self._classes.setdefault(node.name, []).append(node)
        inherits: dict[str, set[str]] = {}
        for edge in self.graph.edges:
            if edge.edge_type is EdgeType.INHERITS:
                inherits.setdefault(edge.source, set()).add(edge.target)
        self._inherits = inherits  # targets outside the project included
        self._bases: dict[str, list[Node]] = {}  # class id -> its project bases
        self._built_on: dict[str, list[str]] = {}
        self._protocols: dict[str, list[str]] = {}  # method -> ids of its protocols
        for same_name in self._classes.values():
            for node in same_name:
                for base in node.metadata.get("bases", ()):
                    found = self._base_classes(node, _base_name(base), inherits)
                    self._bases.setdefault(node.id, []).extend(found)
                    for parent in found:
                        self._built_on.setdefault(parent.id, []).append(node.id)
        for node in self.graph.nodes.values():
            owner = self.graph.nodes.get(node.parent_class)
            if owner and any(
                self._is_protocol(owner, base)
                for base in owner.metadata.get("bases", ())
            ):
                self._protocols.setdefault(node.name, []).append(owner.id)

    def _base_classes(
        self, node: Node, name: str, inherits: dict[str, set[str]]
    ) -> list[Node]:
        """The project classes that ``name`` in the bases of ``node`` can be."""
        named = [item for item in self._classes.get(name, []) if item is not node]
        linked = [item for item in named if item.id in inherits.get(node.id, ())]
        near = [item for item in named if item.file_path == node.file_path]
        return linked or near or named

    def _built_from(self, class_id: str) -> list[str]:
        """The class and everything that is built on it."""
        return _reach([class_id], lambda item: self._built_on.get(item, ()))

    def _family(self, class_id: str) -> set[str]:
        """The classes an object with the methods of this one can be made of.

        These are the classes built on it and all that those are built on. In
        `class Svc(FmtMixin, Base)` that makes Base family of FmtMixin.
        """
        return set(
            _reach(
                self._built_from(class_id),
                lambda item: [base.id for base in self._bases.get(item, ())],
            )
        )

    def _through_family(self, node: Node, known: set[str]) -> list[str]:
        """What calls the method of the same name in a base or derived class.

        `self.run()` in Base runs the `run` of Child when the object is a Child.
        A protocol counts as a base class: it is not declared as one.
        """
        if not node.parent_class or node.name in ("__init__", "constructor"):
            return []
        family = {*self._family(node.parent_class), *self._protocols.get(node.name, ())}
        users: set[str] = set()
        own = {f"{item}.{node.name}" for item in family}  # `super().run()`
        for method in own - {node.id}:
            users |= self._users.get(method, set()) - own
            users |= self._module_users.get(method, set())
        return sorted(users - known - {node.id})

    # ── reasons to doubt "nothing uses it" ───────────────────────────
    def _doubts(self, node: Node, mentions: dict[str, Any]) -> list[Reason]:
        if not isinstance(self._mentions, dict) or not isinstance(self._unread, dict):
            return [
                Reason(
                    "old_map",
                    "This map was made by an older codebase-map, which did not "
                    "record what it could not read. Run `codebase-map generate` "
                    "and ask again.",
                )
            ]
        reasons: list[Reason] = []
        if mentions["total"]:
            message = (
                f"The name '{node.name}' is used in a way CBM could not link, so "
                "something may depend on it. Look at these places:"
            )
            reasons.append(Reason("mentioned", message))
        parent = self.graph.nodes.get(node.parent_class)
        for owner in (node, parent):
            decorator = _registering_decorator(owner)
            if owner is not None and decorator:
                message = (
                    f"'{owner.name}' has the decorator @{decorator}, so a framework "
                    "may call it without any call in the code."
                )
                reasons.append(Reason("decorated", message))
                break
        # HC-AI | ticket: FDD-TOOL-CODEMAP
        if _is_on_window(node):
            message = (
                f"'{node.name}' is put on `window`, so the browser, a page or another "
                "script may call it without any call in the code."
            )
            reasons.append(Reason("on_window", message))
        if "shares_name" in node.metadata:
            message = (
                f"Another function of this file is called '{node.name}' too and is "
                "not in the map, so what is known here may be about the other one."
            )
            reasons.append(Reason("shares_name", message))
        if "object_shared" in node.metadata:
            message = (
                f"'{node.name}' is in the object '{node.metadata['object']}', which "
                "other code can use as a whole, and that does not say which of its "
                "functions it calls."
            )
            reasons.append(Reason("object_shared", message))
        path = _posix(node.file_path)
        info = self._files.get(path, {})
        state = info.get("open")
        if state == "loaded_whole" and node.id in info.get("taken_late", ()):
            state = None  # all that loads the file takes this function
        outside = _can_be_used_outside(node, parent)
        if state == "used_as_value" and (outside or path.endswith(".py")):
            message = (
                f"Some code uses {path} as one object, for example to go through "
                "everything in it, and that does not say which functions it calls."
            )
            reasons.append(Reason("file_used_as_value", message))
        elif outside:
            if state == "not_imported":
                message = (
                    f"No file that CBM reads imports {path}, so it may be started "
                    "from outside: by a framework, a URL, a test runner or by hand."
                )
                reasons.append(Reason("file_not_imported", message))
            elif state == "loaded_whole":
                message = (
                    f"{path} is loaded as a whole, by an import() or a require(), "
                    "and that does not say which of its functions are used."
                )
                reasons.append(Reason("file_loaded_whole", message))
            elif parent is None and (_is_entry_point(node) or is_test(path)):
                message = (
                    f"'{node.name}' has a name, or is in a file, that frameworks and "
                    "hosts look for, so it may be called without any call in the code."
                )
                reasons.append(Reason("entry_point", message))
        importer = info.get("default_used_in")
        if importer and "export_default" in (parent or node).metadata:
            message = (
                f"{importer} imports something under a path CBM could not follow. It "
                f"may be '{(parent or node).name}', the default export of {path}."
            )
            reasons.append(Reason("import_not_resolved", message))
        if _SPECIAL_NAME.fullmatch(node.name) and node.name != "__init__":
            message = (
                f"Python or a tool calls a function named '{node.name}' by itself."
            )
            reasons.append(Reason("special_name", message))
        if parent and any(
            "calls_by_name" in self.graph.nodes[item].metadata
            for item in self._family(parent.id)
        ):
            message = (
                f"'{parent.name}' calls its methods by a name it works out while "
                "running, and this may be one of them."
            )
            reasons.append(Reason("called_by_name", message))
        is_method = bool(node.parent_class)
        if is_method and node.name in _SPECIAL_METHODS and not path.endswith(".py"):
            message = f"JavaScript calls a method named '{node.name}' by itself."
            reasons.append(Reason("special_name", message))
        # A mixin meets the framework in the class that is built on both
        users = self._built_from(parent.id) if parent else [node.id]
        built = ((item, self._outside_base(self.graph.nodes[item])) for item in users)
        user, base = next((pair for pair in built if pair[1]), ("", ""))
        if base and node.name != "__init__":
            where = "in a class built on" if parent else "built on"
            if parent and user != parent.id:
                where = f"part of '{self.graph.nodes[user].name}', a class built on"
            message = (
                f"'{node.name}' is {where} {base}, which is not in this project and "
                "may use it."
            )
            reasons.append(Reason("outside_base", message))
        unsearched = self._unsearched()
        if unsearched and not reasons:
            message = (
                f"CBM could not search {_listed(unsearched)}. Leave a file out with "
                "`exclude` in the config if it does not matter."
            )
            reasons.append(Reason("not_searched", message))
        return reasons

    def _is_protocol(self, node: Node, base: str) -> bool:
        """True when ``base`` of the class ``node`` is ``typing.Protocol``."""
        if _base_name(base) != "Protocol" or not node.file_path.endswith(".py"):
            return False
        written = base.split("[")[0]
        if "." in written:
            return bool(_TYPING.fullmatch(written))
        targets = self._inherits.get(node.id, ())
        known = [item for item in targets if item.endswith(".Protocol")]
        return not known or any(map(_TYPING.fullmatch, known))

    def _has_outside_caller(self, node: Node) -> bool:
        """True for a route, a command or a function in a file of a framework."""
        parent = self.graph.nodes.get(node.parent_class)
        if _registering_decorator(node) or _registering_decorator(parent):
            return True
        if _is_on_window(node):
            return True
        outside = parent is None and _can_be_used_outside(node, parent)
        return outside and _is_entry_point(node)

    def _mentions_of(self, node: Node) -> dict[str, Any]:
        table = self._mentions if isinstance(self._mentions, dict) else {}
        name = node.name
        parent = self.graph.nodes.get(node.parent_class)
        if name in ("__init__", "constructor") and parent:
            node, name = parent, parent.name
        entry = table.get(name) or {}
        places = [str(place) for place in entry.get("at", [])]
        total = int(entry.get("total", 0))
        if total == len(places):
            # Naming itself in its own body is not a use. This is only sure when
            # every place is listed.
            places = [place for place in places if not _inside(node, place)]
            total = len(places)
        return {"total": total, "at": places[:MAX_PLACES]}

    def _outside_base(self, node: Node, seen: frozenset[str] = frozenset()) -> str:
        """The first base class of ``node`` that is not project code, or ""."""
        for base in node.metadata.get("bases", ()):
            name = _base_name(base)
            if name in _PLAIN_BASES or self._is_protocol(node, base):
                continue
            if name.endswith(("Error", "Exception", "Warning")):
                continue
            # `class Printer(rich.Printer)` is not built on itself
            parents = [item for item in self._classes.get(name, []) if item is not node]
            if not parents:
                return name
            for parent in parents:
                if parent.id in seen:
                    continue
                found = self._outside_base(parent, seen | {node.id})
                if found:
                    return found
        return ""

    # ── what CBM did not read ────────────────────────────────────────
    def _unsearched(self) -> list[str]:
        unread = self._unread if isinstance(self._unread, dict) else {}
        reasons = (TOO_LARGE, UNREADABLE)
        # A file that could not be decoded was still searched as text. One that
        # could not be opened has no hash.
        return [
            path
            for path, info in unread.items()
            if info.get("reason") in reasons
            and (path not in self._files or not info.get("hash"))
        ]

    def _unread_summary(self) -> Optional[dict[str, Any]]:
        if not isinstance(self._unread, dict):
            return None
        by_type: dict[str, int] = {}
        for path in self._unread:
            suffix = posixpath.splitext(path)[1]
            by_type[suffix] = by_type.get(suffix, 0) + 1
        ordered = sorted(by_type.items(), key=lambda item: (-item[1], item[0]))
        return {
            "total": len(self._unread),
            "by_type": dict(ordered),
            "not_searched": self._unsearched(),
        }

    def _not_in_map(self, query: str, unread: Optional[dict[str, Any]]) -> list[Reason]:
        message = (
            f"'{query}' is not in the map. It may be spelled differently, or be made "
            "in a way CBM does not recognise as a function."
        )
        reasons = [Reason("not_in_map", message)]
        if unread is None:
            message = (
                "This map does not record which files it could not read. Run "
                "`codebase-map generate` again to see them."
            )
            reasons.append(Reason("old_map", message))
        elif unread["total"]:
            kinds = ", ".join(f"{n} {kind}" for kind, n in unread["by_type"].items())
            files = "file" if unread["total"] == 1 else "files"
            message = (
                f"It may be in the {unread['total']} code {files} CBM did not read "
                f"({kinds})."
            )
            reasons.append(Reason("unread_files", message))
        return reasons

    # ── finding what the user typed ──────────────────────────────────
    def _find(self, query: str) -> tuple[list[Node], bool]:
        """The functions ``query`` names, and whether that is only a close match.

        An id, a name, or the end of an id (``CustomerService.create``) is exact.
        Anything looser is used only when a single function fits.
        """
        node = self.graph.get_node(query)
        if node:
            return [node], False
        nodes = sorted(self.graph.nodes.values(), key=lambda n: n.id)
        exact = [n for n in nodes if n.name == query]
        exact = exact or [n for n in nodes if n.id.endswith(f".{query}")]
        if exact:
            return exact, False
        close = self._close(query, nodes)
        return (close, True) if len(close) == 1 else ([], False)

    @staticmethod
    def _close(query: str, nodes: list[Node]) -> list[Node]:
        lowered = query.lower().strip()
        if not lowered:
            return []
        return [n for n in nodes if n.name.lower() == lowered] or [
            node
            for node in nodes
            if lowered in node.name.lower()
            or ("." in lowered and lowered in node.id.lower())
        ]

    def _suggest(self, query: str) -> list[dict[str, str]]:
        nodes = sorted(self.graph.nodes.values(), key=lambda n: (n.name, n.id))
        near = difflib.get_close_matches(
            query, sorted(self._names), n=_MAX_SUGGESTIONS, cutoff=0.6
        )
        picked = self._close(query, nodes)
        similar = [n for name in near for n in nodes if n.name == name]
        picked += [n for n in similar if n not in picked]
        return [
            {"name": n.name, "id": n.id, "file": _posix(n.file_path)}
            for n in picked[:_MAX_SUGGESTIONS]
        ]


def _reach(start: list[str], step: Callable[[str], Iterable[str]]) -> list[str]:
    """``start`` and all that repeating ``step`` leads to, each once."""
    found, seen = list(start), set(start)
    for item in found:  # grows while it is read
        for following in step(item):
            if following not in seen:
                seen.add(following)
                found.append(following)
    return found


def _base_name(base: Any) -> str:
    """``Base`` of ``app.Base[T]``."""
    return str(base).split("[")[0].split("(")[0].split(".")[-1]


def _is_entry_point(node: Node) -> bool:
    """True when a framework or a host finds the function by its file or name."""
    in_file = _ENTRY_FILES.search(_posix(node.file_path))
    return bool(in_file or _ENTRY_NAMES.fullmatch(node.name))


def _is_on_window(node: Node) -> bool:
    """True for `window.save = function () {}`."""
    return node.metadata.get("object") == "window" and not node.parent_class


def _registering_decorator(node: Optional[Node]) -> str:
    """The first decorator of ``node`` that may hand it to a caller, or ""."""
    for decorator in node.decorators if node else ():
        name = decorator.split("(")[0].split(".")[-1]
        if name not in _PLAIN_DECORATORS:
            return decorator
    return ""


def _can_be_used_outside(node: Node, parent: Optional[Node]) -> bool:
    """True when code outside the project's own files can reach ``node``."""
    owner = parent or node
    if _posix(node.file_path).endswith(".py"):  # no export keyword, a convention
        private = [n for n in (node, owner) if n.name.startswith("_")]
        return all(n.name.startswith("__") for n in private)
    return bool(owner.metadata.get("exported"))


def _inside(node: Node, place: str) -> bool:
    path, _, line = place.rpartition(":")
    return (
        path == _posix(node.file_path)
        and node.line_start <= int(line) <= node.line_end
        and not is_beside(node, int(line))
    )


def _places(count: int) -> str:
    return "1 place" if count == 1 else f"{count} places"


def _listed(paths: list[str]) -> str:
    text = ", ".join(paths[:3])
    return text if len(paths) <= 3 else f"{text} and {len(paths) - 3} more"


def _posix(path: str) -> str:
    return path.replace("\\", "/")
