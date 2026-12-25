# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-102: what the TypeScript parser makes of each place in a script.

``impact`` looks for names in the text and has to know which of them an edge
accounts for. The parser reads no calls in a comment, on a line that imports, or
before the body on the line that declares a function: `run(cb = make()) {`. In
`const run = function (cb = make()) {` it does. This module lets the parser read
the script once more and notes where it looks, so there is no second set of rules
to keep up to date. It relies on the methods that ``_Reading`` overrides; the
tests compare the two on every sample app.

Nothing here tells a type from a value: the `Row` of `run(row: Row) {` has no edge
and is reported like any other name. A guess that is wrong hides a use.

``read_templates`` does the same for template literals: the parser says which parts of
them are text and strings, and which are code.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from pathlib import Path

from codebase_map.graph.models import Edge, Node
from codebase_map.parsers.function_values import FunctionValue, segments
from codebase_map.parsers.typescript_parser import (
    _ARROW_OPEN,
    _CLASS_DECL,
    _DECORATOR,
    TypeScriptParser,
    _CodeLines,
)
from codebase_map.parsers.wrapped_values import FoundIn, Wrapped

INNER = "\0"  # stands for a "`" in the text of ``read_templates``
_BACKTICK = re.compile(r"(?<!\\)((?:\\\\)*)`")  # not the escaped one of `\``
Part = tuple[int, int, bool]  # start, end, and whether it is a string in `${...}`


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
        # (segment, number of decorators) of each function and class
        self.declared: list[tuple[int, int]] = []
        self.named: list[tuple[int, str, int]] = []  # (segment, name, its line)
        self._segment = 0
        self.wrapped: list[Wrapped] = []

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
        self,
        text: str,
        caller_id: str,
        edges: list[Edge],
        module_file: str = "",
        at: int = 0,
    ) -> None:
        self.searched[self._segment] = len(text)

    def _make_node(self, *args, **kwargs) -> Node:
        node = super()._make_node(*args, **kwargs)
        self.declared.append((self._segment, len(node.decorators)))
        self.named.append((self._segment, node.name, node.line_start))
        return node

    def _mark_objects(self, nodes, in_code, in_source, shared) -> None:
        self.calls = in_code[0]

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # They change nothing about where the parser looks for calls
    def _add_wrapped(self, file: FoundIn, values: list[Wrapped], make) -> list[Node]:
        self.wrapped = values
        return []

    def _add_values(self, *args) -> None:
        pass

    # What an edge or a node holds is of no use here
    def _mark_receivers(self, *args) -> None:
        pass

    def _import_edges(self, *args) -> list[Edge]:
        return []

    def _mark_exported(self, nodes: list[Node], code_lines: list[str]) -> None:
        nodes.clear()  # no fingerprints

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def _extract_fdd(self, lines: list[str]) -> dict[int, str]:
        """No ticket numbers: the search for them is slow in a long line of data.

        A page is read here with all of it, for example an image in base64.
        """
        return {}


class ScriptText:
    """The lines of one script; lines count from 1 and columns from 0."""

    def __init__(self, source: str) -> None:
        self._line_offsets = [0]  # where each line starts in the code
        self._linked: set[int] = set()  # offsets
        self._names: dict[tuple[int, str], set[int]] = {}  # (line, name) -> columns
        try:
            self._follow(source)
        except Exception:  # noqa: BLE001 — as in ``parse_file``: there are no edges
            self._line_offsets = [0]

    def _follow(self, source: str) -> None:
        read = _Reading()
        read._parse_source(source, Path("script"), "")
        code, calls = read.code.split("\n"), read.calls.split("\n")
        self._segments = segments(list(zip(code, calls)), read.values)
        self._offsets = [segment.offset for segment in self._segments]
        self._searched = read.searched
        self._link(read.declared)
        for text in code:
            self._line_offsets.append(self._line_offsets[-1] + len(text) + 1)
        self._note_names(read.named)
        for value in read.wrapped:
            line = bisect_right(self._line_offsets, value.at)
            column = value.at - self._line_offsets[line - 1]
            self._names.setdefault((line, value.name), set()).add(column)

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def _note_names(self, named: list[tuple[int, str, int]]) -> None:
        """Note where each declaration has its name."""
        for position, name, line in named:
            # `const save = (` is only known for a function where its "=>" is
            while position and self._segments[position].line_number > line:
                position -= 1
            segment = self._segments[position]
            found = _ARROW_OPEN.match(segment.code)
            column = found.start("name") if found and found["name"] == name else -1
            if column < 0:
                word = re.search(rf"(?<![\w$]){re.escape(name)}(?![\w$])", segment.code)
                if word is None:
                    continue
                column = word.start()
            column += segment.offset - self._line_offsets[line - 1]
            self._names.setdefault((line, name), set()).add(column)

    def _link(self, declared: list[tuple[int, int]]) -> None:
        """Note the base classes, and the decorators of a declaration."""
        places: list[int] = []  # the segments that hold a decorator
        names: list[int] = []
        for position, segment in enumerate(self._segments):
            decorator = _DECORATOR.match(segment.code)
            # among the arguments of another one all of the segment is searched
            if decorator and self._searched.get(position) == (
                len(segment.code) - decorator.end()
            ):
                places.append(position)
                names.append(segment.offset + decorator.start("name"))
        for position, count in declared:
            last = bisect_left(places, position)
            self._linked.update(names[last - count : last])
            segment = self._segments[position]
            found = _CLASS_DECL.match(segment.code)
            if found and found.group("base") and "." not in found.group("base"):
                self._linked.add(segment.offset + found.start("base"))

    def _offset(self, line: int, column: int) -> int:
        """The same place in the code, or -1 where the parser read none.

        That is in the comment that ends a line, or anywhere if it gave up.
        """
        if line >= len(self._line_offsets):
            return -1
        offset = self._line_offsets[line - 1] + column
        return offset if offset < self._line_offsets[line] - 1 else -1

    def is_searched(self, line: int, column: int) -> bool:
        """True where the parser looks for calls."""
        offset = self._offset(line, column)
        if offset < 0:
            return False
        position = bisect_right(self._offsets, offset) - 1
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

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def names_at(self, line: int, name: str) -> set[int]:
        """The columns where the functions called ``name`` are declared.

        In `const App = { send: save, save: () => 2 }` only the second `save` is one.
        """
        return self._names.get((line, name), set())


# HC-AI | ticket: FDD-TOOL-CODEMAP
class _TemplateReader(_CodeLines):
    """Reads the lines of a file and notes what in its template literals is no code.

    A comment is not noted: in JSX, `<p>// {save()}</p>`, it may be none.
    """

    def __init__(self, nested: bool = True) -> None:
        super().__init__(nested)
        self.parts: list[Part] = []
        self._offset = 0  # of the line

    def clean(self, line: str) -> tuple[str, str]:
        cleaned = super().clean(line)
        self._offset += len(line) + 1
        return cleaned

    def _template_step(self, line: str, index: int) -> int:
        in_text = not self.templates[-1]
        stop = super()._template_step(line, index)
        start, end = self._offset + index, self._offset + stop
        if in_text:
            start -= 1  # with the "`", the "}" or the line break before it
            if self.parts and self.parts[-1][1] > start:  # it goes on
                start = self.parts.pop()[0]
            self.parts.append((start, end, False))
        elif line[index] in "\"'" and stop > index + 1:
            self.parts.append((start, end, True))
        return stop


def read_templates(text: str) -> tuple[str, dict[tuple[int, int], list[Part]]]:
    """What the parser makes of the template literals in a script.

    The first is ``text`` with ``INNER`` for each "`" that is inside a literal, so
    that a search which pairs each of the others with the next finds the whole of a
    literal. The second has the parts of each literal that are text or a string, by
    where it starts and ends. It is empty when the parser lost its way in the file.
    """
    if "${" not in text:
        return text, {}
    lines = text.split("\n")
    reader, cleaned = _TemplateReader.read_all(lines)
    ends: list[int] = []  # each "`" that starts or ends a literal
    offset = 0
    for number, (code, calls) in enumerate(cleaned):
        # only ``calls`` shows the inside of a literal; both stop at a comment
        marks = {mark.end() for mark in _BACKTICK.finditer(calls)}
        inner = {end for end in marks if code[end - 1] == " "}
        ends += (offset + end for end in sorted(marks - inner))
        offset += len(lines[number]) + 1
        if inner:
            lines[number] = _BACKTICK.sub(
                lambda mark: mark[1] + (INNER if mark.end() in inner else "`"),
                lines[number],
            )
    if not reader.nested:
        return "\n".join(lines), {}
    starts = [part[0] for part in reader.parts]
    literals: dict[tuple[int, int], list[Part]] = {}
    for first, end in zip(ends[::2], ends[1::2]):
        start = first - 1  # where the "`" is
        inside = slice(bisect_left(starts, start), bisect_left(starts, end))
        literals[start, end] = reader.parts[inside]
    return "\n".join(lines), literals
