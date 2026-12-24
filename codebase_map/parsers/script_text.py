# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-102: what the TypeScript parser makes of each place in a script.

``impact`` looks for names in the text and has to know which of them an edge
accounts for. The parser reads no calls in a comment, on a line that imports, or
before the body on the line that declares a function: `run(cb = make()) {`. This
module follows the parser with its own patterns, so a change to what
``TypeScriptParser._parse_source`` searches belongs here too. The tests compare
the two on every sample app.
"""

from __future__ import annotations

import re
from bisect import bisect_left

from codebase_map.parsers.typescript_parser import (
    _ARROW_CONST,
    _ARROW_OPEN,
    _ARROW_TAIL,
    _CLASS_DECL,
    _DECORATOR,
    _FUNC_DECL,
    _IMPORT_LINE,
    _MAX_SIGNATURE_LINES,
    _METHOD_DECL,
    TypeScriptParser,
    _CodeLines,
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
_MAX_MARKS = 200  # how many are looked at; beyond that it counts as a value
_MAX_LOOK_BACK = 200


class ScriptText:
    """The lines of one script; lines count from 1 and columns from 0.

    ``declared`` holds the lines that a function or class of the graph starts on.
    """

    def __init__(self, source: str, declared: set[int]) -> None:
        cleaner = _CodeLines()
        cleaned = [cleaner.clean(line) for line in source.split("\n")]
        self._code = [code for code, _ in cleaned]
        self._searched = [calls for _, calls in cleaned]
        self._declared = {line for line in declared if line <= len(cleaned)}
        self._linked: set[tuple[int, int]] = set()
        self._closing: set[int] = set()  # where a multi-line arrow's list ends
        self._parts: dict[int, _Declaration] = {}
        self._decorators()
        for line in self._declared:
            self._declaration(line)

    def is_searched(self, line: int, column: int) -> bool:
        """True where the parser looks for calls."""
        return self._searched[line - 1][column : column + 1].strip() != ""

    def is_linked(self, line: int, column: int) -> bool:
        """True for `Base` in `class Page extends Base` and in `@Base() run() {`.

        They have an edge without being a call.
        """
        return (line, column) in self._linked

    def in_signature(self, line: int) -> bool:
        """True on the first and the last line of a declaration, or a decorator."""
        if line in self._declared or line in self._closing:
            return True
        return _DECORATOR.match(self._code[line - 1]) is not None

    def _blank(self, line: int, end: int) -> None:
        self._searched[line - 1] = " " * end + self._searched[line - 1][end:]

    def _decorators(self) -> None:
        """Import lines, and the decorators that belong to a declaration."""
        pending: list[tuple[int, int]] = []
        parens = 0  # open "(" of a decorator whose arguments span lines
        for line, code in enumerate(self._code, 1):
            if parens > 0:
                parens += code.count("(") - code.count(")")
                continue
            decorator = _DECORATOR.match(code)
            if decorator:
                pending.append((line, decorator.start("name")))
                parens = max(code.count("(") - code.count(")"), 0)
                self._blank(line, decorator.end())
            elif _IMPORT_LINE.match(code):
                self._blank(line, len(code))
            elif line in self._declared:
                self._linked.update(pending)
                pending = []
            elif code.strip():
                pending = []

    def _declaration(self, line: int) -> None:
        """Leave out what stands before the body, and note the base class."""
        code = self._code[line - 1]
        declared = _CLASS_DECL.match(code)
        if declared:
            self._blank(line, len(code))
            if declared.group("base") and "." not in declared.group("base"):
                self._linked.add((line, declared.start("base")))
            return
        is_arrow = _ARROW_CONST.match(code) is not None
        if is_arrow or not _ARROW_OPEN.match(code):
            tail = TypeScriptParser._body_tail(code, is_arrow)
            self._blank(line, len(code) - len(tail))
            return
        # `const name = (`: the line where the list of parameters ends
        parens = code.count("(") - code.count(")")
        last = min(line + _MAX_SIGNATURE_LINES, len(self._code))
        for later in range(line + 1, last + 1):
            code = self._code[later - 1]
            end = TypeScriptParser._closing_paren(code, parens)
            if end >= 0:
                arrow = _ARROW_TAIL.match(code[end + 1 :])
                if arrow:
                    self._blank(later, end + 1 + arrow.end())
                    self._closing.add(later)
                break
            parens += code.count("(") - code.count(")")

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def is_value(self, line: int, column: int) -> bool:
        """True unless the name at this place of a signature is part of a type.

        `Row` is one in `run(a: Row, b = 1): Map<Row> {`, but not in
        `run(a = Row, b = pick({ c: Row })) {`. In doubt it is a value.
        """
        code = self._code[line - 1]
        if code[column : column + 1].strip() == "":
            return True  # in a template literal
        if line not in self._parts:
            self._parts[line] = _Declaration(code)
        return self._parts[line].is_value(column)


class _Declaration:
    """Where the values are on a line that declares or decorates."""

    def __init__(self, code: str) -> None:
        self._code = code
        self._marks = [m for m in _MARKS.finditer(code) if m.group("mark")]
        self._at = [mark.start() for mark in self._marks]
        self._first = 0  # what stands before it is a name or a type
        self._body = len(code)  # from here on there are values
        self._decorator = 0  # the end of `@Base`
        self._heritage = (0, 0)  # `mix(Base)` of `extends mix(Base) implements Row`
        decorator, declared = _DECORATOR.match(code), _CLASS_DECL.match(code)
        arrow = _ARROW_CONST.match(code) or _ARROW_OPEN.match(code)
        if decorator:
            self._first = self._decorator = decorator.end()
        elif declared:
            base = _HERITAGE.match(code, declared.end("name"))
            body = code.find("{", declared.end())
            self._first = body if body >= 0 else len(code)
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
                    comma = colon = arrow = False
            elif mark in ")]}" or (mark == ">" and touches):
                closed.append(mark)
            elif closed or comma:
                continue
            elif mark in ",;":
                comma = True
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
        return in_body or (arrow and not colon)
