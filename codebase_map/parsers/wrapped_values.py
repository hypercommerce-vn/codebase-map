# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-103: functions that a wrapper makes at the top level of a script.

    const Card = memo(() => { load(); return null; });
    const getX = createServerFn({ method: "GET" }).handler(async () => load());
    const Page = lazy(() => import("./Page"));
    const Button = withAuth(BaseButton);

What a wrapper returns cannot be known from the text. A variable that is no function
after all costs a node too many. One that is left out hides whoever uses it, and with
that the users of all the code inside. So a call that gets a function counts, apart
from a short list of those that surely give data.

No node is made for:

* functions in an object: `createSlice({ reducers: { add(state) {} } })`
* `exports.x = wrap(...)`, and `x = wrap(...)` below `let x`
* `export default wrap(...)`, which has no name
* `a ?? wrap(...)`, `on ? wrap(...) : b`
* `new X(...)`
* `const { a } = wrap(...)`

The parser reads a file as before and what is found here comes on top: the calls in
such a statement stay calls of the file, for the wrapper may run the function at once.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import Counter
from typing import Any, Callable, Iterator, NamedTuple, Optional

from codebase_map.graph.models import Edge, EdgeType, Node
from codebase_map.parsers.function_values import _NAME, _Reader, expression_ends
from codebase_map.parsers.script_scopes import HIDDEN, Scopes

# Methods that give data, or run the function here and now. Called without an object
# most of them are something else: `pipe(map(toRow))` of a library makes a function.
_GIVES_DATA = frozenset(
    "map filter find findIndex findLast findLastIndex reduce reduceRight sort toSorted"
    " some every flatMap forEach from fromEntries replace replaceAll"
    " then catch finally refine superRefine transform preprocess"
    " setTimeout setInterval setImmediate queueMicrotask requestAnimationFrame"
    " requestIdleCallback hoisted fn spyOn mock doMock mockImplementation".split()
)
_GIVES_DATA_ALONE = frozenset(
    "setTimeout setInterval setImmediate queueMicrotask requestAnimationFrame"
    " requestIdleCallback".split()
)
_TEST_DOUBLES = frozenset(("vi", "jest", "sinon"))

# `const X: Props<` whose "=" is on a later line; the reader finds the others
_ANNOTATED = re.compile(
    rf"^[ \t]*(?P<target>(?:export\s+)?(?:const|let|var)\s+)(?P<name>{_NAME})\s*(?=:)",
    re.MULTILINE,
)
_DECLARATOR = re.compile(rf"\s*(?P<name>{_NAME})\s*(?=:|=(?![=>]))")
_IN_ANNOTATION = re.compile(r"=>|[=(\[{<>;\n)\]}]")
_MAX_TYPE_PARTS = 200
_AWAIT = re.compile(r"await\b\s*")
_NEW = re.compile(r"new\b\s*[\w$]+(?:\s*\.\s*[\w$]+)*\s*")
_WORD = re.compile(_NAME)
_MEMBER = re.compile(rf"\?\.\s*#?(?P<optional>{_NAME})?|\.\s*#?(?P<name>{_NAME})")
# `(lazy as any)(...)`: what stands in the brackets is called
_IS_CALLED = re.compile(r"[.(\[`]|\?\.|!\s*[.(]")
_CAST = re.compile(r"(?:as|satisfies)\b")
_OPERATOR = re.compile(r"(?!\+\+|--)[-+*/%&|^<>=?:.]|!=|(?:in|instanceof)\b")
_FUNCTION_OR_BRACKET = re.compile(r"=>|\bfunction\b|[(\[{<]")
_ALONE = re.compile(rf"(?P<name>{_NAME})\s*!?\s*(?=[,)]|(?:as|satisfies)\b)")

# `() => import("./Page")` hands the module on; `await import(...)` does not
_LOADED = re.compile(
    r"(?:=>\s*(?:\(\s*)?|\breturn\s+)import\s*\(\s*(?P<quote>[\"'])\s*(?P=quote)"
    r"\s*,?\s*\)"
)
# These use the default export of what they load, and nothing else
_TAKES_DEFAULT = frozenset(("lazy", "dynamic", "defineAsyncComponent"))
_ITS_ARGUMENT = re.compile(r"\s*(?:async\s*)?\(\s*\)\s*(?:=>\s*\{\s*)?")
STATED = "*"
_THEN = re.compile(rf"\s*\.\s*(?P<name>{_NAME})\s*\(")
_MAX_PICK = 500  # characters of `(m) => ({ default: m.Page })`
_PICK = re.compile(
    rf"\s*\(?\s*(?:(?P<module>{_NAME})|\{{\s*(?P<key>{_NAME})\s*"
    rf"(?::\s*(?P<local>{_NAME})\s*)?,?\s*\}})\s*(?::[^=]*)?\)?\s*=>\s*(?P<body>\S.*)",
    re.DOTALL,
)
_RETURNED = re.compile(r"\{\s*return\b(?P<body>.*?)[\s;]*\}\s*", re.DOTALL)
_IN_BRACKETS = re.compile(r"\((?P<body>.*)\)\s*", re.DOTALL)
_AS_DEFAULT = re.compile(r"\{\s*default\s*:(?P<body>[^{}]*)\}\s*")
_PICKED = re.compile(
    rf"(?P<owner>{_NAME})(?:\s*\.\s*(?P<member>{_NAME}))?"
    r"(?:\s+(?:as|satisfies)\b.*)?[\s,]*",
    re.DOTALL,
)


class Wrapped(NamedTuple):
    """`const name = wrapper(...)`; positions are offsets in the file's code."""

    name: str
    at: int  # where the name is
    start: int
    end: int
    wrapper: str
    is_exported: bool
    has_function: bool  # one is written in the call
    names: list[tuple[str, int]]  # arguments that are just a name, and where
    # What `import("./file")` gives: (where the file is named, what is taken of it, who
    # says that this is all). The second is "" when it cannot be told. The third is
    # ``STATED`` when the code itself does, a name such as "lazy" or "React" when it is
    # so as long as that is the one of the library, or "".
    loaded: list[tuple[int, str, str]]


class _Link(NamedTuple):
    """One call of `wrap(a).with(b)`."""

    name: str
    is_member: bool
    opening: int
    runs_function: bool = False  # `(() => { ... })(`


class _Value(NamedTuple):
    links: list[_Link]
    end: int
    root: str = ""
    is_call: bool = False
    is_function: bool = False  # one in brackets


class _Declared(NamedTuple):
    name: str
    at: int
    start: int
    value: int
    is_exported: bool


def wrapped_values(reader: _Reader, member_suffix: str = "") -> list[Wrapped]:
    """Every top-level variable that a wrapper makes of a function, in order.

    One without a function written in the call is only that if one of ``names`` is a
    function, which the text of this file may not tell.
    """
    return list(_Finder(reader, member_suffix).values())


class _Finder:
    def __init__(self, reader: _Reader, member_suffix: str) -> None:
        self._reader = reader
        self._code = reader.code
        self._suffix = member_suffix

    def values(self) -> Iterator[Wrapped]:
        for item in self._statements():
            declared: Optional[_Declared] = item
            until = -1  # looked for once: a statement can declare thousands
            while declared:
                value = self._read(declared.value)
                last = value.end if value.is_call else declared.value
                if last > until:
                    until = self._reader.statement_end(last)
                end = self._reader.closing(last, ",", until)
                found = self._wrapped(declared, value, end)
                if found:
                    yield found
                declared = self._next_declarator(end, until, item)

    # ── where values are ─────────────────────────────────────────────
    def _statements(self) -> Iterator[_Declared]:
        """The first variable of each top-level `const`, `let` and `var`."""
        found: dict[int, tuple[re.Match[str], int]] = {}
        for match in self._reader.assignments():
            if not match["window"]:
                found[match.start("target")] = match, match.end()
        for match in _ANNOTATED.finditer(self._code):
            if match.start("target") not in found:
                value = self._after_annotation(match.end())
                if value:
                    found[match.start("target")] = match, value
        brackets = self._reader.brackets()
        index = inside_until = 0
        for start in sorted(found):
            while index < len(brackets) and brackets[index][0] < start:
                inside_until = max(inside_until, brackets[index][1])
                index += 1
            if inside_until > start:
                continue
            match, value = found[start]
            is_exported = match["target"].startswith("export")
            place = match.start("name")
            yield _Declared(match["name"], place, start, value, is_exported)

    def _next_declarator(
        self, end: int, until: int, first: _Declared
    ) -> Optional[_Declared]:
        """The `b` of `const a = 1, b = wrap(...)`, if there is a value."""
        while end < until and self._code.startswith(",", end):
            match = _DECLARATOR.match(self._code, end + 1)
            if match:
                value = match.end() + 1
                if self._code.startswith(":", match.end()):
                    value = self._after_annotation(match.end())
                if value:
                    at = match.start("name")
                    exported = first.is_exported
                    return _Declared(match["name"], at, at, value, exported)
            end = self._reader.closing(end + 1, ",", until)
        return None

    def _after_annotation(self, colon: int) -> int:
        """Where the value starts after `: Props<A> = `, or 0 when there is none."""
        code = self._code
        depth, position = 0, colon + 1
        for _ in range(_MAX_TYPE_PARTS):
            found = _IN_ANNOTATION.search(code, position)
            if not found:
                return 0
            at, token = found.start(), found[0]
            position = found.end()
            if token in ("(", "[", "{"):
                position = self._reader.end_of(at)
                if not position:
                    return 0
            elif token == "<":
                depth += 1
            elif token == ">":
                depth -= 1
            elif token == "\n":
                if depth > 0:
                    continue
                following = self._reader.skip_space(at)
                before = code[max(at - 10, colon) : at]
                if expression_ends(before, code[following : following + 10]):
                    return 0
            elif token == "=" and depth <= 0:
                return position
            elif token in (";", ")", "]", "}"):
                return 0
        return 0

    # ── what a value is ──────────────────────────────────────────────
    def _wrapped(self, item: _Declared, value: _Value, end: int) -> Optional[Wrapped]:
        has_function = False
        names: list[tuple[str, int]] = []
        waiting = [value]  # no recursion: `a(b(c(...)))` can be thousands deep
        for call in waiting:
            if not self._makes_function(call):
                continue
            for link in call.links:
                if link.runs_function or self._gives_data(link):
                    continue
                for start, stop in self._arguments(link.opening):
                    alone = _ALONE.match(self._code, start)
                    if self._has_function(start, stop):
                        has_function = True
                    elif alone:
                        names.append((alone["name"], start))
                    else:
                        inner = self._read(start)
                        has_function = has_function or inner.is_function
                        waiting.append(inner)
        if not has_function and not names:
            return None
        while self._code[end - 1 : end].isspace():
            end -= 1
        named = [link.name for link in value.links if link.name]
        wrapper = named[-1].removesuffix(self._suffix) if named else ""
        loaded = self._loads(item.value, end, value) if has_function else []
        place = item.name, item.at, item.start, end, wrapper, item.is_exported
        return Wrapped(*place, has_function, names, loaded)

    def _makes_function(self, value: _Value) -> bool:
        return (
            value.is_call
            and not self._gives_data(value.links[-1])
            and value.root not in _TEST_DOUBLES
        )

    def _gives_data(self, link: _Link) -> bool:
        name = link.name.removesuffix(self._suffix) if self._suffix else link.name
        return name in (_GIVES_DATA if link.is_member else _GIVES_DATA_ALONE)

    def _arguments(self, opening: int) -> Iterator[tuple[int, int]]:
        close = self._reader.end_of(opening) - 1
        position = opening + 1
        while position < close:
            stop = self._reader.closing(position, ",", close)
            start = self._reader.skip_space(position)
            if start < stop:
                yield start, stop
            position = stop + 1

    def _has_function(self, start: int, stop: int) -> bool:
        """True for a function that stands here itself, in no bracket."""
        while found := _FUNCTION_OR_BRACKET.search(self._code, start, stop):
            if len(found[0]) > 1:
                return True
            start = self._reader.end_of(found.start()) or found.end()
        return False

    def _read(self, start: int) -> _Value:
        """The calls of the expression that starts here."""
        code, reader = self._code, self._reader
        nothing = _Value([], start)
        at = reader.skip_space(start)
        around = 0  # where the brackets around all of it end
        root, name, runs_function = "", "", False
        while True:
            waits = _AWAIT.match(code, at)
            at = waits.end() if waits else at
            if not code.startswith("(", at):
                break
            position = reader.end_of(at)
            if not position:
                return nothing
            runs_function = self._has_function(at + 1, position - 1)
            if _IS_CALLED.match(code, reader.skip_space(position)):
                break
            if runs_function:
                return nothing._replace(is_function=True)
            around = around or position
            at = reader.skip_space(at + 1)
        if not code.startswith("(", at):
            word = _NEW.match(code, at) or _WORD.match(code, at)
            if not word:
                return nothing
            position = word.end()
            root = name = word[0]
            if word.re is _NEW:
                root = name = "new"
                if code.startswith("<", position):
                    position = reader.type_arguments_end(position) or position
                if code.startswith("(", position):
                    position = reader.end_of(position)
        links: list[_Link] = []
        is_member = ends_in_call = False
        while position:
            at = reader.skip_space(position)
            if member := _MEMBER.match(code, at):
                position = member.end()
                named = member["name"] or member["optional"]
                if named:
                    name, is_member, ends_in_call = named, True, False
            elif code.startswith("(", at):
                links.append(_Link(name, is_member, at, runs_function and not links))
                position = reader.end_of(at)
                name, is_member, ends_in_call = "", False, True
            elif code.startswith("[", at):
                position = reader.end_of(at)
                name, is_member, ends_in_call = "", True, False
            elif code.startswith("`", at):
                position = code.find("`", at + 1) + 1
                name, is_member, ends_in_call = "", False, False
            elif code.startswith("<", at):
                arguments = reader.type_arguments_end(at)
                if not arguments:
                    break
                position = arguments
            elif code.startswith("!", at) and not code.startswith("!=", at):
                if "\n" in code[position:at]:
                    break
                position = at + 1
            else:
                break
        if not position or not ends_in_call:
            return nothing
        if around:
            if not self._ends_at(position, at, ")"):
                return nothing
            position, at = around, reader.skip_space(around)
        is_call = self._ends_at(position, at, ";,)]}")
        return _Value(links, position, root, is_call)

    def _ends_at(self, position: int, at: int, closers: str) -> bool:
        """True when the expression that was read up to ``position`` is over there.

        ``at`` is where the code goes on.
        """
        following = self._code[at : at + 1]
        if not following or following in closers or _CAST.match(self._code, at):
            return True
        if _OPERATOR.match(self._code, at):
            return False
        return "\n" in self._code[position:at]

    # ── what `import()` gives ────────────────────────────────────────
    def _loads(self, start: int, end: int, value: _Value) -> list[tuple[int, str, str]]:
        found: list[tuple[int, str, str]] = []
        last = value.links[-1]
        takes_default = last.name.removesuffix(self._suffix) in _TAKES_DEFAULT
        for match in _LOADED.finditer(self._code, start, end):
            taken = "default"
            then = self._then(match.end())
            if then:
                taken = self._picked(then.end(), self._reader.end_of(then.end() - 1))
                if self._then(self._reader.end_of(then.end() - 1)):
                    taken = ""
            by = STATED if then and taken not in ("", "default") else ""
            if not by and taken and takes_default:  # `lazy(retry(...))` is not clear
                between = self._code[last.opening + 1 : match.start()]
                by = value.root if _ITS_ARGUMENT.fullmatch(between) else ""
            found.append((match.start("quote"), taken, by))
        return found

    def _then(self, position: int) -> Optional[re.Match[str]]:
        found = _THEN.match(self._code, position) if position else None
        name = found["name"].removesuffix(self._suffix) if found else ""
        return found if name == "then" else None

    def _picked(self, start: int, end: int) -> str:
        """`Page` of `(m) => ({ default: m.Page })` or `(m) => m.Page`, else ""."""
        if not end or end - start > _MAX_PICK:
            return ""
        found = _PICK.fullmatch(self._code, start, end - 1)
        if not found:
            return ""
        body, is_default = found["body"], False
        for pattern in (_RETURNED, _IN_BRACKETS, _AS_DEFAULT, _IN_BRACKETS):
            part = pattern.fullmatch(body.rstrip(" \t\n,"))
            if part:
                body = part["body"].strip()
                is_default = is_default or pattern is _AS_DEFAULT
        value = _PICKED.fullmatch(body)
        if not value:
            return ""
        if found["module"]:
            if value["owner"] != found["module"]:
                return ""
            return value["member"] or ("" if is_default else "default")
        is_key = value["owner"] == (found["local"] or found["key"])
        return found["key"] if is_key and not value["member"] else ""


# ─────────────────────────────────────────────────────────────────────
# What the values are to the rest of the file
# ─────────────────────────────────────────────────────────────────────
class FoundIn(NamedTuple):
    """The file that values were found in."""

    nodes: list[Node]
    edges: list[Edge]
    lines: list[str]
    line_offsets: list[int]  # where each line starts in the code
    scopes: Scopes
    imported: set[str]

    def line_of(self, offset: int) -> int:
        return bisect_right(self.line_offsets, offset)


def add_wrapped(
    file: FoundIn, values: list[Wrapped], make: Callable[[Wrapped, int, int], Node]
) -> list[Node]:
    """Add a node for each of ``values``, unless one has its id already.

    Returns the nodes that are not certain: if there is a function among the names
    that such a call gets is found out by the builder. It is told so by one more edge,
    ``via`` "wrapped", which also has what else needs the other files.
    """
    known = {node.id for node in file.nodes}
    inner = sorted(file.nodes, key=lambda node: node.line_start)
    certain: list[tuple[Wrapped, Node]] = []
    maybe: list[tuple[Wrapped, Node]] = []
    for value in values:
        first, last = file.line_of(value.start), file.line_of(value.end - 1)
        node = make(value, first, last)
        if node.id not in known:
            (certain if value.has_function else maybe).append((value, node))
    spans = sorted([*certain, *maybe], key=lambda pair: pair[0].start)
    _mark_same_name([node for _, node in spans])
    _mark_calls(file, spans)
    _link_inner(file, certain, inner)
    file.nodes.extend(node for _, node in certain)
    by_id = {node.id: node for node in file.nodes}
    places: dict[int, str] = {value.at: node.id for value, node in spans}
    notes: list[dict[str, Any]] = []
    for value, node in spans:
        note = {
            "id": node.id,
            "uses": _functions_named(file, value, node, by_id, places),
            "loads": [
                [text, taken, by if _is_free(file, by, value.at) else ""]
                for at, taken, by in value.loaded
                if (text := _string_at(file, at))
            ],
        }
        if note["uses"] or note["loads"] or not value.has_function:
            notes.append(note)
    if notes:
        note_edge = {"via": "wrapped", "values": notes}
        file.edges.append(Edge("", "", EdgeType.IMPORTS, note_edge))
    return [node for _, node in maybe]


def _is_free(file: FoundIn, name: str, at: int) -> bool:
    """True when the file declares no variable of that name itself."""
    if name in ("", STATED) or name in file.imported:
        return file.scopes.is_import(name, at) if name in file.imported else True
    return file.scopes.variable(name, at) is None


def _mark_same_name(nodes: list[Node]) -> None:
    """`var save = debounce(...)` twice is one node, and what is known is of both."""
    times = Counter(node.id for node in nodes)
    for node in nodes:
        if times[node.id] > 1:
            node.metadata["shares_name"] = True


def _mark_calls(file: FoundIn, spans: list[tuple[Wrapped, Node]]) -> None:
    """Note on each call which wrapped value it is written in, and if its name is
    something else there than the function of this name.

    `const save = debounce((save) => save())` calls its parameter.
    """
    starts = [value.start for value, _ in spans]
    places: dict[str, set[int]] = {}
    for value, _ in spans:
        places.setdefault(value.name, set()).add(value.at)
    owner = {node.id: node for node in file.nodes}
    for edge in file.edges:
        at = edge.metadata.get("at")
        if at is None:
            continue
        name = edge.target
        if "receiver" not in edge.metadata:
            if name in places:
                if file.scopes.variable(name, at) not in places[name]:
                    edge.metadata["hidden"] = True
            elif name in file.imported and not file.scopes.is_import(name, at):
                edge.metadata["hidden"] = True
        index = bisect_right(starts, at) - 1
        if index < 0 or at >= spans[index][0].end:
            continue
        value, node = spans[index]
        caller = owner.get(edge.source)
        first = file.line_of(value.start)
        # a caller that starts before the value has it because its end was not found
        if caller is None or caller.line_start <= first:
            edge.metadata["in_wrapped"] = node.id


def _link_inner(
    file: FoundIn, certain: list[tuple[Wrapped, Node]], inner: list[Node]
) -> None:
    """Link each value to the functions that are written in it.

    Not by ``nested_in``: what the parser and ``mentions`` conclude from that has to
    stay as it is for these functions.
    """
    starts = [node.line_start for node in inner]
    for _, node in certain:
        first = bisect_right(starts, node.line_start)
        last = bisect_right(starts, node.line_end)
        inside = {item.id for item in inner[first:last]}
        for item in inner[first:last]:
            if item.parent_class in inside or item.metadata.get("nested_in") in inside:
                continue
            item.metadata["wrapped_in"] = node.id
            nested = {"via": "nested"}
            file.edges.append(Edge(node.id, item.id, EdgeType.CALLS, nested))


def _functions_named(
    file: FoundIn,
    value: Wrapped,
    node: Node,
    by_id: dict[str, Node],
    places: dict[int, str],
) -> list[list[str]]:
    """What the names stand for that the wrapper gets.

    ["own", node id], or ["import", name] for the builder to look up.
    """
    found: list[list[str]] = []
    module = node.id[: -len(value.name)]
    for name, at in value.names:
        if name in file.imported and file.scopes.is_import(name, at):
            found.append(["import", name])
            continue
        place = file.scopes.variable(name, at)
        if place is None or place == HIDDEN:
            continue
        target = by_id.get(module + name)
        if place in places:
            found.append(["own", places[place]])
        elif target is not None and target.line_start == file.line_of(place):
            found.append(["own", target.id])
    return found


def _string_at(file: FoundIn, at: int) -> str:
    """The text of the string whose quote is at ``at``.

    By line and column: a line of the code is shorter than its text where a comment
    ends it, so offsets are not the same in both.
    """
    line = file.line_of(at)
    column = at - file.line_offsets[line - 1]
    text = file.lines[line - 1]
    return text[column + 1 : text.find(text[column], column + 1)]


def put_in_note(edges: list[Edge], maybe: list[Node]) -> None:
    """Hand the nodes that are not certain to the builder, once they are complete."""
    by_id = {node.id: node for node in maybe}
    for edge in edges if maybe else ():
        if edge.metadata.get("via") == "wrapped":
            for note in edge.metadata["values"]:
                if note["id"] in by_id:
                    note["node"] = by_id[note["id"]].to_dict()


def one_of_each_id(
    scripts: list[tuple[list[Node], list[Edge]]], is_left_out: Callable[[str], bool]
) -> None:
    """The rule of ``add_wrapped`` for the scripts of a page, which share their names.

    ``is_left_out`` tells of a node id that it is of no interest.
    """
    plain = {n.id for nodes, _ in scripts for n in nodes if "wrapped" not in n.metadata}

    def is_out(node_id: str) -> bool:
        return node_id in plain or is_left_out(node_id)

    kept: list[Node] = []
    for nodes, edges in scripts:
        out = {n.id for n in nodes if "wrapped" in n.metadata and is_out(n.id)}
        nodes[:] = [n for n in nodes if "wrapped" not in n.metadata or n.id not in out]
        kept += [node for node in nodes if "wrapped" in node.metadata]
        for edge in edges:
            if edge.metadata.get("via") == "wrapped":
                values = edge.metadata["values"]
                out |= {note["id"] for note in values if is_out(note["id"])}
                values[:] = [note for note in values if note["id"] not in out]
        if not out:
            continue
        for node in nodes:
            if node.metadata.get("wrapped_in") in out:
                del node.metadata["wrapped_in"]
        for edge in edges:
            if edge.metadata.get("in_wrapped") in out:
                del edge.metadata["in_wrapped"]
        # in this script only the links to what is inside start from such an id
        edges[:] = [edge for edge in edges if edge.source not in out]
    _mark_same_name(kept)


def share_calls(nodes: list[Node], edges: list[Edge]) -> list[Edge]:
    """Give each wrapped value the calls that are written in it.

    Once they are linked, so that nothing changes for the calls of the file.
    """
    known = {node.id for node in nodes if "wrapped" in node.metadata}
    maybe: dict[str, dict[str, Any]] = {}
    for edge in edges:
        if edge.metadata.get("via") == "wrapped":
            for note in edge.metadata["values"]:
                if "node" in note:
                    maybe[note["id"]] = note
    if not known and not maybe:
        return edges
    copies: list[Edge] = []
    for edge in edges:
        owner = edge.metadata.get("in_wrapped")
        if not owner:
            continue
        metadata = dict(edge.metadata)
        del metadata["in_wrapped"]
        if "module_level" in metadata:
            del metadata["module_level"]
        else:
            del edge.metadata["in_wrapped"]
        if owner in known:
            copies.append(Edge(owner, edge.target, edge.edge_type, metadata))
        elif owner in maybe:
            maybe[owner].setdefault("calls", []).append([edge.target, metadata])
    return [*edges, *copies]
