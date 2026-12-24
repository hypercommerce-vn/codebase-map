# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-102: what the TypeScript parser makes of each place in a script.

``impact`` looks for names in the text and has to know which of them an edge
accounts for. The parser reads no calls in a comment, on a line that imports, or
before the body on the line that declares a function: `run(cb = make()) {`. In
`const run = function (cb = make()) {` it does. This module lets the parser read
the script once more and notes where it looks, so there is no second set of rules
to keep up to date. It relies on the methods that ``_Reading`` overrides; the
tests compare the two on every sample app.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from pathlib import Path
from typing import NamedTuple

from codebase_map.graph.models import Edge, Node
from codebase_map.parsers.function_values import FunctionValue, Segment, segments
from codebase_map.parsers.typescript_parser import (
    _ARROW_CONST,
    _ARROW_OPEN,
    _CLASS_DECL,
    _DECORATOR,
    _FUNC_DECL,
    _METHOD_DECL,
    TypeScriptParser,
)

# `class Page<T extends Row> extends Base`, up to the base class
_HERITAGE = re.compile(r"\s*(?:<.*>\s*)?extends\s")
_IMPLEMENTS = re.compile(r"\bimplements\s")
# What shows where a value or a type starts. The first three say nothing about it:
# `a == b`, `a ?? b`, and the `?` of `a?: Row` and `a?.b`.
_MARKS = re.compile(r"[=!<>]=+|\?\?=?|\?(?=\s*[.:,)=])|(?P<mark>=>|[()\[\]{}<>,;:=?])")
_CLOSES = {"(": ")", "[": "]", "{": "}", "<": ">"}
_TYPE_WORD = re.compile(r"\b(?:as|is|satisfies)\s+(?:[\w$.]+\s*[|&]\s*)*$")
_TYPED_VARIABLE = re.compile(r"\b(?:const|let|var)\s+[\w$]+\s*:\s*[^=;]*$")
_GENERIC = re.compile(r"<\s*[\w$]+\s+extends\s")  # `<T extends Row>`
_PARAMETERS = re.compile(r"\b(?:function\b[\s*]*[\w$]*|async\s*)$")
_TOUCHES = re.compile(r"[\w$)\]}>]")  # before a "(" or "<" that belongs to a name
# What stands before the "{" of a function: `)` or `): Row`
_BEFORE_BODY = re.compile(r"\)\s*(?::\s*[\w$](?:[^=(){};]*[\w$>\]])?\s*)?$")
_PARENS = re.compile(r"[()]")
_MAX_MARKS = 200  # how many are looked at; beyond that it counts as a value
_MAX_LOOK_BACK = 200


# HC-AI | ticket: FDD-TOOL-CODEMAP
class _Reading(TypeScriptParser):
    """The parser, taking notes instead of making edges.

    It reads a file in segments: lines, or parts of a line that holds a function
    value. What it searches for calls is always the last part of a segment.
    """

    def __init__(self) -> None:
        self.values: list[FunctionValue] = []
        self.code = self.calls = ""  # the two views of the file
        self.searched: dict[int, int] = {}  # segment -> how much of its end
        # (segment, line, decorators) of each function and class; the line is an
        # earlier one when a list of parameters ends on this segment
        self.declared: list[tuple[int, int, int]] = []
        self._segment = 0

    def _one_of_each_name(  # type: ignore[override]
        self, values: list[FunctionValue], code: str
    ) -> tuple[list[FunctionValue], set[str]]:
        self.values, left_out = super()._one_of_each_name(values, code)
        self.code = code
        return self.values, left_out

    def _close_ended_values(  # type: ignore[override]
        self, open_funcs: list, position: int
    ) -> None:
        self._segment = position
        super()._close_ended_values(open_funcs, position)

    def _harvest_calls(  # type: ignore[override]
        self, text: str, caller_id: str, edges: list[Edge], module_file: str = ""
    ) -> None:
        self.searched[self._segment] = len(text)

    def _make_node(self, *args, **kwargs) -> Node:
        node = super()._make_node(*args, **kwargs)
        self.declared.append((self._segment, node.line_start, len(node.decorators)))
        return node

    def _mark_objects(self, nodes, in_code, in_source, shared) -> None:
        self.calls = in_code[0]

    # What an edge or a node holds is of no use here
    def _import_edges(self, *args) -> list[Edge]:
        return []

    def _mark_exported(self, nodes: list[Node], code_lines: list[str]) -> None:
        nodes.clear()  # no fingerprints


class ScriptText:
    """The lines of one script; lines count from 1 and columns from 0."""

    def __init__(self, source: str) -> None:
        read = _Reading()
        try:
            read._parse_source(source, Path("script"), "")
        except Exception:  # noqa: BLE001 — as in ``parse_file``: there are no edges
            read = _Reading()
            read.code = read.calls = "\n" * len(source.splitlines())
        self._code = read.code
        code, calls = read.code.split("\n"), read.calls.split("\n")
        self._line_offsets = [0]
        for text in code:
            self._line_offsets.append(self._line_offsets[-1] + len(text) + 1)
        self._segments = segments(list(zip(code, calls)), read.values)
        self._offsets = [segment.offset for segment in self._segments]
        self._searched = read.searched
        self._linked: set[int] = set()  # offsets
        self._parts: dict[int, _Part] = {}  # segment -> the declaration it is in
        self._read: dict[_Part, _Declaration] = {}
        self._decorators(read.declared)
        for position, line, _ in read.declared:
            self._declaration(position, line)
        self._signatures = {
            self._segments[position].line_number for position in self._parts
        }

    def _offset(self, line: int, column: int) -> int:
        """The same place in the code, or -1 in the comment that ends a line."""
        offset = self._line_offsets[line - 1] + column
        return offset if offset < self._line_offsets[line] - 1 else -1

    def _segment_at(self, offset: int) -> int:
        return bisect_right(self._offsets, offset) - 1

    def is_searched(self, line: int, column: int) -> bool:
        """True where the parser looks for calls."""
        offset = self._offset(line, column)
        if offset < 0:
            return False
        position = self._segment_at(offset)
        segment = self._segments[position]
        column = offset - segment.offset
        if column < len(segment.calls) - self._searched.get(position, 0):
            return False
        return segment.calls[column : column + 1].strip() != ""

    def is_linked(self, line: int, column: int) -> bool:
        """True for `Base` in `class Page extends Base` and in `@Base() run() {`.

        They have an edge without being a call.
        """
        return self._offset(line, column) in self._linked

    def in_signature(self, line: int) -> bool:
        """True on the first and the last line of a declaration, or a decorator."""
        return line in self._signatures

    def _decorators(self, declared: list[tuple[int, int, int]]) -> None:
        """Link the decorators that belong to a declaration."""
        places: list[int] = []  # the segments that hold one
        names: list[int] = []
        for position, segment in enumerate(self._segments):
            decorator = _DECORATOR.match(segment.code)
            if not decorator:
                continue
            self._parts[position] = _part(segment)
            # among the arguments of another one all of the segment is searched
            rest = len(segment.code) - decorator.end()
            if self._searched.get(position) == rest:
                places.append(position)
                names.append(segment.offset + decorator.start("name"))
        for position, _, count in declared:
            last = bisect_left(places, position)
            self._linked.update(names[last - count : last])

    def _declaration(self, position: int, line: int) -> None:
        """Note what is a signature, and the base class."""
        segment = self._segments[position]
        if segment.value:
            self._function_value(segment.value)
            return
        self._parts[position] = _part(segment)
        declared = _CLASS_DECL.match(segment.code)
        if declared and declared.group("base") and "." not in declared.group("base"):
            self._linked.add(segment.offset + declared.start("base"))
        if segment.line_number != line:
            # it ends the parameters of `const name = (`
            while segment.line_number > line or not _ARROW_OPEN.match(segment.code):
                position -= 1
                segment = self._segments[position]
            self._parts[position] = _part(segment)

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def _function_value(self, value: FunctionValue) -> None:
        """The same for `const f = function (` and `init(`, cut in segments."""
        starts = {self._line_at(value.start): value.body}
        starts[self._line_at(value.body)] = value.body
        if value.is_arrow and self._code[value.body - 1] == "(":
            opened = 1
            for bracket in _PARENS.finditer(self._code, value.body, value.end):
                opened += 1 if bracket.group() == "(" else -1
                if not opened:
                    starts.setdefault(self._line_at(bracket.start()), -1)
                    break
        for line, body in starts.items():
            start = max(value.start, self._line_offsets[line])
            end = min(value.end, self._line_offsets[line + 1] - 1)
            part = _Part(start, end, min(body, end), value.is_arrow)
            first = bisect_left(self._offsets, start)
            for position in range(first, bisect_left(self._offsets, end)):
                self._parts[position] = part

    def _line_at(self, offset: int) -> int:
        return bisect_right(self._line_offsets, offset) - 1

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def is_value(self, line: int, column: int) -> bool:
        """True unless the name at this place of a signature is part of a type.

        `Row` is one in `run(a: Row, b = 1): Map<Row> {`, but not in
        `run(a = Row, b = pick({ c: Row })) {`. In doubt it is a value.
        """
        offset = self._offset(line, column)
        if self._code[offset : offset + 1].strip() == "":
            return True  # in a template literal or a comment
        part = self._parts.get(self._segment_at(offset))
        if part is None:
            return True  # beside a declaration: `}, api = save, run() {`
        if part not in self._read:
            self._read[part] = _Declaration(self._code[part.start : part.end], part)
        return self._read[part].is_value(offset - part.start)


# HC-AI | ticket: FDD-TOOL-CODEMAP
class _Part(NamedTuple):
    """A line that declares or decorates, or a part of it, as offsets."""

    start: int
    end: int
    body: int = -1  # of a function value: where its parameters start
    is_arrow: bool = False


def _part(segment: Segment) -> _Part:
    return _Part(segment.offset, segment.offset + len(segment.code))


class _Declaration:
    """Where the values are on a line that declares or decorates."""

    def __init__(self, code: str, part: _Part) -> None:
        self._code = code
        self._marks = [m for m in _MARKS.finditer(code) if m.group("mark")]
        self._at = [mark.start() for mark in self._marks]
        self._first = 0  # what stands before it is a name or a type
        self._body = len(code)  # from here on there are values
        self._decorator = 0  # the end of `@Base`
        self._heritage = (0, 0)  # `mix(Base)` of `extends mix(Base) implements Row`
        decorator, declared = _DECORATOR.match(code), _CLASS_DECL.match(code)
        arrow = _ARROW_CONST.match(code) or _ARROW_OPEN.match(code)
        if part.body >= 0:
            self._first = parameters = part.body - part.start
            if not part.is_arrow:
                tail = TypeScriptParser._body_tail(code[parameters:], False)
                self._body -= len(tail)
            elif code.endswith("(", 0, parameters):
                self._first -= 1  # `(a: Row) => {` is read as a whole
            else:
                self._body = parameters  # `row => {`
        elif decorator:
            self._first = self._decorator = decorator.end()
        elif declared:
            base = _HERITAGE.match(code, declared.end("name"))
            body = code.find("{", declared.end())
            self._first = body if body >= 0 else len(code)
            depth = 0
            for mark in self._marks[bisect_left(self._at, self._first) :]:
                depth += {"{": 1, "}": -1}.get(mark.group(), 0)
                if not depth:
                    self._body = mark.end()  # other code follows the class
                    break
            if base:
                types = _IMPLEMENTS.search(code, base.end())
                if not types:
                    self._first = self._body = base.end()
                else:
                    self._heritage = (base.end(), types.start())
        elif arrow:
            self._first = code.index("=", arrow.end("name")) + 1
        else:
            declared = _FUNC_DECL.match(code) or _METHOD_DECL.match(code)
            if declared:
                self._first = code.index("(", declared.end("name")) + 1
                self._body -= len(TypeScriptParser._body_tail(code, False))

    def is_value(self, column: int) -> bool:
        """Read back from a name to what decides: `=`, a call, or a type."""
        if column < self._decorator:
            return True  # `@Base` that belongs to no declaration
        first = self._first
        in_body = column >= self._body
        if in_body:
            first = self._body
        elif self._heritage[0] <= column < self._heritage[1]:
            first, in_body = self._heritage[0], True
        if column < first:
            return False
        code = self._code
        near = max(first, column - _MAX_LOOK_BACK)
        if _TYPE_WORD.search(code, near, column):
            return False
        if _TYPED_VARIABLE.search(code, near, column):
            return False
        last = bisect_left(self._at, column)
        closed: list[str] = []  # brackets that close before the name
        # Between the name and the bracket it stands in: a comma, `:`, and `=>`
        comma = colon = arrow = False
        after = False  # it stands after a statement, not in the brackets of a type
        for at in range(last - 1, max(last - _MAX_MARKS, 0) - 1, -1):
            mark, start = self._marks[at].group(), self._at[at]
            if start < first:
                break
            near = max(first, start - _MAX_LOOK_BACK)
            touches = _TOUCHES.match(code, start - 1) if start else None
            if mark in _CLOSES:
                if _CLOSES[mark] in closed:
                    while closed.pop() != _CLOSES[mark]:
                        pass
                elif mark == "<":
                    if touches or _GENERIC.match(code, start, column):
                        return False  # `Map<Row`, `<T extends Row`
                elif not closed:
                    if mark == "(":
                        if colon:
                            return False  # `(a: Row`
                        if touches and not _PARAMETERS.search(code, near, start):
                            return True  # `pick(Row`
                    elif mark == "{" and _BEFORE_BODY.search(code, near, start):
                        return True  # `(a): Foo { return Row`
                    comma = colon = arrow = after = False
            elif mark in ")]}" or (mark == ">" and touches):
                closed.append(mark)
            elif closed or comma:
                continue
            elif mark in ",;":
                comma, after = True, mark == ";"
            elif mark == "=>":
                arrow = arrow or not colon
            elif mark == ":":
                # `(a): Row => b` has the type of the arrow function, not of `b`
                if not (arrow and code[near:start].rstrip().endswith(")")):
                    colon = True
            elif mark == "?":
                colon = False  # `a ? b : Row`
            elif mark == "=":
                return not colon
        else:
            if last > _MAX_MARKS:
                return True
        return in_body or after or (arrow and not colon)
