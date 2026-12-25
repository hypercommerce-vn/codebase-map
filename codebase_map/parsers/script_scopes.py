# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Which variable a name stands for at one place of a TypeScript/JavaScript file.

    import { api } from "./api";
    api.save();                       // the import
    rows.map((api) => api.save());    // the parameter

A call may only be linked through an import, or to an object of the file, where no
other variable of that name hides it. This is no parser: it looks at each place
that has the name and tells by what is around it whether a variable is declared
there, and for which part of the file. When that is not clear it says so, and a
part that is too large only costs a link.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import Counter
from heapq import heappop, heappush
from typing import NamedTuple

from codebase_map.parsers.function_values import _Reader

HIDDEN = -1  # some variable, but it is not clear which

_VARIABLE = re.compile(r"\b(?P<kind>const|let|var|using)\s+\Z")
_NAMED = re.compile(r"\b(?:function\b\s*\*?|(?:class|enum|namespace|module)\s)\s*\Z")
_NO_PARAMETERS = re.compile(r"\b(?:if|while|for(?:\s+await)?|switch|with)\s*\Z")
_LOOP = re.compile(r"\bfor(?:\s+await)?\s*\Z")
# `f(x = api)`, `(on ? api : b)`, `(a, b: api)`: a value or a type, no parameter
_VALUE_AHEAD = re.compile(r"[=?:+*/&|<>!-]\s*\Z")
_ARROW = re.compile(r"\s*=>")
_TARGET = re.compile(r"\s*(?::[^=;(){}]*)?=(?![=>])")  # what follows a pattern
_LOOPED = re.compile(r"\s*(?:of|in)\b")
_REQUIRED = re.compile(
    r"\s*=\s*require\(\s*(?P<quote>[\"'])\s*(?P=quote)\s*\)(?!\s*(?:\?\.|[.(\[!]))"
)
_DECLARATOR = re.compile(r"\b(?:const|let|var)\s")
_ENDS_DECLARATOR = re.compile(r"\s*(?:=(?!=)|[,;:]|!\s*:|\n|\Z)")
_LINE_SPACE = re.compile(r"[^\S\n]*")

_NAME = re.compile(r"(?:(?<![\w$.])|(?<=\.\.\.))[A-Za-z_$][\w$]*")

_FEW = 8  # names that are looked for one by one
_FAR = 200  # how much of the text before a place is looked at


def _joins(code: str, at: int, name: str) -> bool:
    """True when the name goes on after what was found at ``at``."""
    after = code[at + len(name) : at + len(name) + 1]
    return after.isalnum() or after in ("_", "$")


class _Variable(NamedTuple):
    at: int
    start: int  # the part of the file that knows it
    end: int
    is_import: bool = False  # `const api = require("./api")`
    is_function: bool = False


class _Known:
    """The variables of one name that a place knows. The nearest has the least code.

    A file can declare the same name thousands of times, so they are not all compared
    at each place where one comes or goes.
    """

    def __init__(self) -> None:
        self._sizes: list[int] = []  # a heap, also of some with nothing left
        self._last: dict[int, list[tuple[int, _Variable]]] = {}  # a heap for each
        self._count: Counter[int] = Counter()
        self._functions: Counter[int] = Counter()

    def add(self, variable: _Variable) -> None:
        size = variable.end - variable.start
        if size not in self._last:
            self._last[size] = []
            heappush(self._sizes, size)
        heappush(self._last[size], (-variable.at, variable))
        self._count[size] += 1
        self._functions[size] += variable.is_function

    def remove(self, variable: _Variable) -> None:
        size = variable.end - variable.start
        self._count[size] -= 1
        self._functions[size] -= variable.is_function

    def nearest(self, at: int) -> _Variable | int | None:
        while self._sizes and not self._count[self._sizes[0]]:
            del self._last[heappop(self._sizes)]
        if not self._sizes:
            return None
        size = self._sizes[0]
        last = self._last[size]
        while last[0][1].end <= at:
            heappop(last)
        # of several functions of one name, such as overloads, the last one counts
        is_clear = self._count[size] in (1, self._functions[size])
        return last[0][1] if is_clear else HIDDEN


class Scopes:
    """Answers for one file; ``code`` and ``calls`` are its two views."""

    def __init__(self, code: str, calls: str, reader: _Reader) -> None:
        self.code = code
        self.calls = calls
        self._reader = reader
        self._variables: dict[str, list[_Variable]] = {}
        self._places: dict[str, list[int]] = {}  # of every name
        # {name: (where the answer changes, the answer from there on)}
        self._answers: dict[str, tuple[list[int], list[_Variable | int | None]]] = {}
        self._in_text: dict[tuple[str, int], bool] = {}
        # every bracket that is closed, with the one around it
        self._starts: list[int] = []
        self._ends: list[int] = []
        self._outer: list[int] = []

    def _pair(self) -> None:
        """Note the brackets, once a name asks for them; many files never do."""
        open_ones: list[int] = []
        for index, (start, end) in enumerate(self._reader.brackets()):
            while open_ones and self._ends[open_ones[-1]] <= start:
                open_ones.pop()
            self._starts.append(start)
            self._ends.append(end)
            self._outer.append(open_ones[-1] if open_ones else -1)
            open_ones.append(index)

    def variable(self, name: str, at: int) -> int | None:
        """Where the variable is declared that ``name`` means at ``at``.

        None when the file declares none, as for an import, and ``HIDDEN`` when
        it cannot be told.
        """
        found = self._find(name, at)
        return found.at if isinstance(found, _Variable) else found

    def is_import(self, name: str, at: int) -> bool:
        """True when ``name``, which the file imports, means the import here."""
        found = self._find(name, at)
        if isinstance(found, _Variable):
            return found.is_import
        # `const api = require("./api")` inside a function is known only there
        return found is None and not any(v.is_import for v in self._all(name))

    def opening(self, at: int) -> int:
        """Where the innermost bracket or element around ``at`` starts, or -1."""
        if not self._starts:
            self._pair()
        group = self._around(at)
        return self._starts[group] if group >= 0 else -1

    def in_element(self, at: int) -> bool:
        """True in `<Row api={api}>`, where `api=` is an attribute."""
        opening = self.opening(at)
        return opening >= 0 and self.code[opening] == "<"

    def _find(self, name: str, at: int) -> _Variable | int | None:
        if self.code[at : at + 1] == " " and self._hidden_in_text(name, at):
            return HIDDEN
        if name not in self._answers:
            self._answers[name] = self._answers_for(self._all(name))
        changes, answers = self._answers[name]
        return answers[bisect_right(changes, at)]

    def _answers_for(
        self, variables: list[_Variable]
    ) -> tuple[list[int], list[_Variable | int | None]]:
        changes = sorted({at for v in variables for at in (v.start, v.end)})
        starting = sorted(variables, key=lambda v: v.start, reverse=True)
        ending = sorted(variables, key=lambda v: v.end, reverse=True)
        known = _Known()
        answers: list[_Variable | int | None] = [None]
        for at in changes:
            while ending and ending[-1].end <= at:
                known.remove(ending.pop())
            while starting and starting[-1].start <= at:
                known.add(starting.pop())
            answers.append(known.nearest(at))
        return changes, answers

    def _hidden_in_text(self, name: str, at: int) -> bool:
        """For code in a template literal, which ``code`` does not show."""
        start = max(self.code.rfind("`", 0, at), 0)
        if (name, start) not in self._in_text:
            end = self.code.find("`", at)
            text = self.calls[start : end if end > 0 else None]
            word = rf"(?<![\w$.]){re.escape(name)}(?![\w$])(?!\s*(?:\?\.|\.))"
            self._in_text[name, start] = re.search(word, text) is not None
        return self._in_text[name, start]

    def _all(self, name: str) -> list[_Variable]:
        if name not in self._variables:
            if not self._starts:
                self._pair()
            found = (self._declared(at, at + len(name)) for at in self._named(name))
            self._variables[name] = [v for v in found if v]
        return self._variables[name]

    def _named(self, name: str) -> list[int]:
        """Every place that has the name, but not `.name`."""
        code = self.code
        if len(self._variables) >= _FEW:  # one search for all is faster then
            if not self._places:
                for word in _NAME.finditer(code):
                    self._places.setdefault(word[0], []).append(word.start())
            return self._places.get(name, [])
        places: list[int] = []
        at = code.find(name)
        while at >= 0:
            if _NAME.match(code, at, at + len(name)) and not _joins(code, at, name):
                places.append(at)
            at = code.find(name, at + len(name))
        return places

    # ── what a place declares ────────────────────────────────────────
    def _declared(self, at: int, end: int) -> _Variable | None:
        code = self.code
        before = code[max(at - _FAR, 0) : at]
        after = code[end : end + 1]
        if after in (".", "(") and not before.endswith((" ", "\t", "\n", "*")):
            return None  # most places
        kind = _VARIABLE.search(before)
        if kind:
            return self._of_statement(at, end, kind["kind"])
        named = _NAMED.search(before)
        if named:
            is_function = named[0].startswith("function")
            return _Variable(at, *self._block(at), is_function=is_function)
        if _ARROW.match(code, end):
            return self._parameter(at, at, self._arrow_body(end))
        group = self._around(at)
        opening = code[self._starts[group]] if group >= 0 else ""
        first = before.rstrip()[-1:]
        if opening == "(":
            region = self._parameters(group)
            if region and not self._is_value(before):
                if self._goes_on(end):
                    return None
                return self._parameter(at, self._starts[group], region)
            if _LOOP.search(self._before(group)) and first == ",":
                return self._of_statement(at, end, "let")  # `for (let i = 0, api`
            return None
        if opening in ("{", "[") and first and first in "{[,:.":
            if not self._goes_on(end) and not (
                opening == "{" and _NEXT.match(code, end)[0].endswith(":")
            ):
                found = self._of_pattern(at, group)
                if found:
                    return found
        if first == "," and opening in ("", "{") and _ENDS_DECLARATOR.match(code, end):
            if self._is_declarator(at, group):
                return _Variable(at, *self._block(at))
        return None

    def _goes_on(self, end: int) -> bool:
        """True for `api.x`, `api()`, `api + 1`: a use, not a declaration."""
        return _NEXT.match(self.code, end)[0].strip() not in _AFTER_DECLARED

    def _is_value(self, before: str) -> bool:
        return bool(_VALUE_AHEAD.search(before)) and not before.rstrip().endswith("...")

    def _of_statement(self, at: int, end: int, kind: str) -> _Variable:
        is_import = _REQUIRED.match(self.code, end) is not None
        group = self._around(at)
        if group >= 0 and self.code[self._starts[group]] == "(":  # `for (const x of`
            return self._parameter(at, self._starts[group], self._statement(group))
        block = self._function(at) if kind == "var" else self._block(at)
        return _Variable(at, *block, is_import)

    def _of_pattern(self, at: int, group: int) -> _Variable | None:
        """`const { a: [api] } = x`, `({ api }) => ...`, `catch ({ api }) {`."""
        code = self.code
        while group >= 0 and code[self._starts[group]] in "{[":
            start, end = self._starts[group], self._ends[group]
            before = self._before(group)
            kind = _VARIABLE.search(before)
            if kind:
                found = self._of_statement(start, end, kind["kind"])
                return found._replace(at=at)
            outer = self._outer[group]
            is_target = _TARGET.match(code, end)
            last = before.rstrip()[-1:]
            if outer >= 0 and code[self._starts[outer]] == "(":
                region = self._parameters(outer)
                if region and last in "(,.":
                    return self._parameter(at, self._starts[outer], region)
            if is_target and last != "=":
                # `({ api } = x)`, `let a = 1, { api } = x`
                return _Variable(at, *self._block(start))
            if not last or last not in "{[,:.":
                return None
            group = outer
        return None

    def _is_declarator(self, at: int, group: int) -> bool:
        """True for the second name of `let a = 1, api = 2`."""
        start = self._starts[group] + 1 if group >= 0 else 0
        start = max(start, at - 10 * _FAR)
        places = [m.start() for m in _DECLARATOR.finditer(self.code, start, at)]
        for place in reversed(places):
            if self._around(place) == group:
                between = self._reader.closing(place, ";")
                return between > at
        return False

    # ── parts of the file ────────────────────────────────────────────
    def _around(self, at: int) -> int:
        """The innermost bracket around ``at``, or -1."""
        index = bisect_right(self._starts, at - 1) - 1
        while index >= 0 and self._ends[index] <= at:
            index = self._outer[index]
        return index

    def _before(self, group: int) -> str:
        start = self._starts[group]
        return self.code[max(start - _FAR, 0) : start]

    def _block(self, at: int) -> tuple[int, int]:
        """The braces around ``at``, or the whole file."""
        group = self._around(at)
        while group >= 0 and self.code[self._starts[group]] != "{":
            group = self._outer[group]
        if group < 0:
            return 0, len(self.code) + 1
        return self._starts[group], self._ends[group]

    def _function(self, at: int) -> tuple[int, int]:
        """The body of the function around ``at``; more when that is not clear."""
        group = self._around(at)
        while group >= 0:
            start = self._starts[group]
            before = self._before(group).rstrip()
            if self.code[start] == "{":
                if before.endswith("=>"):
                    return start, self._ends[group]
                if before.endswith(")"):
                    inner = self._around(len(self.code[:start].rstrip()) - 1)
                    if inner >= 0 and self._parameters(inner):
                        return start, self._ends[group]
            group = self._outer[group]
        return 0, len(self.code) + 1

    def _parameter(self, at: int, start: int, end: int) -> _Variable:
        return _Variable(at, start, max(end, at + 1))

    def _arrow_body(self, arrow: int) -> int:
        """Where the function ends whose "=>" is next."""
        start = _ARROW.match(self.code, arrow).end()
        return self._body(start)

    def _body(self, start: int) -> int:
        """Where the block or the statement at ``start`` ends."""
        return self._reader.body_end(start)

    def _statement(self, group: int) -> int:
        return self._body(self._ends[group])

    def _parameters(self, group: int) -> int:
        """Where the function ends whose parameters are in ``group``, else 0.

        A `catch (error) {` counts as one.
        """
        code, end = self.code, self._ends[group]
        if _NO_PARAMETERS.search(self._before(group)):
            return 0
        if _ARROW.match(code, end):
            return self._arrow_body(end)
        following = _NEXT.match(code, end)[0].strip()
        if following == "{":
            return self._body(end)
        if following == ":":
            return self._reader.typed_body_end(end)
        return 0


_NEXT = re.compile(r"\s*(?:=>|==|\?\.|\?\s*[:,)=]|.|\Z)", re.DOTALL)
# What may stand after the name of a parameter or in a pattern: `api?: Api`
_AFTER_DECLARED = ("", ",", ")", "}", "]", "=", ":", "?:", "?,", "?)", "?=")
