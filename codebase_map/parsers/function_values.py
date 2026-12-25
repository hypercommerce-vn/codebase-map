# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Functions written as a value in TypeScript / JavaScript code.

    const f = function () {}      window.f = () => {}
    const App = { init() {}, save: function () {}, load: () => {} }

The TS/JS parser reads a file line by line. These functions can start and end in
the middle of a line, so they are looked up in the whole text first. All of this
works on the code-only view of a file, in which strings and comments are blank.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from collections import Counter
from typing import Iterator, NamedTuple

# A line ending with one of these continues on the next line.
_CONTINUATION_ENDINGS = ("=>", "(", "[", "{", ",", "+", "-", "*", "/", "&", "|", "?")
_CONTINUATION_ENDINGS += (":", "=", ".")
# A line starting with one of these continues the previous line.
_CONTINUATION_STARTS = (".", "?", ":", "+", "-", "*", "/", "%", "&", "|", "^", "=", ",")

# These patterns run on the whole file, so a value may start on the line after
# its name.
#   const f = <value>  /  window.f = <value>  /  (window as any).f = <value>
_NAME = r"[A-Za-z_$][\w$]*"
_ASSIGNMENT = re.compile(
    r"^[ \t]*(?P<target>(?:export\s+)?(?:const|let|var)\s+"
    r"|(?P<window>(?:window|globalThis|\(\s*(?:window|globalThis)\s+as\s[^()=]+\))"
    rf"\s*\.\s*))(?P<name>{_NAME})\s*(?::(?:=>|[^=\n])+)?=(?![=>])\s*",
    re.MULTILINE,
)
_TYPE_PARAMETERS = r"(?:<[^()]{0,300}>\s*)?"
# async function* name<T>(
_FUNCTION_VALUE = re.compile(
    rf"(?:async\s+)?function\b\s*(?:\*\s*)?(?:{_NAME}\s*)?{_TYPE_PARAMETERS}\("
)
# async <T>(  /  async x =>
_ARROW_VALUE = re.compile(
    rf"(?:async\b\s*)?(?:{_TYPE_PARAMETERS}(?P<params>\()|{_NAME}\s*=>)"
)
# In an object: `name: <value>` and `async *name(`, `get name(`
_PROPERTY = re.compile(rf"(?P<name>{_NAME})\s*:\s*")
_SHORT_METHOD = re.compile(
    r"(?:async\b\s*)?(?:\*\s*)?(?:(?:get|(?P<setter>set))\s+)?"
    rf"(?P<name>{_NAME})\s*{_TYPE_PARAMETERS}\("
)
# `function () { ... }()` is not a function and `{ a() {}, b() {} }[name]` is not
# an object, but `function () { ... }.bind(this)` is still a function
_BIND = re.compile(r"\s*\.\s*bind\s*\(")
_GOES_ON = re.compile(r"\s*(?:[\[.(`?|&*/%^<>=]|\+(?!\+)|-(?!-)|(?:in|instanceof)\b)")
# `{ ...Emitter.prototype, onChange() {} }`: the other object may call onChange
_TAKES_IN = re.compile(r"\.\.\.|__proto__\s*:")
# HC-AI | ticket: FDD-TOOL-CODEMAP
# `{ create, cancel: cancelBooking, refund: giveBack as Refund }`: a function that
# the object lists. A name with more after it, as in `port.open`, is not one.
_LISTED = re.compile(rf"(?P<name>{_NAME})(?![\w$])\s*(?=[,}}]|(?:as|satisfies)\b)")
_QUOTED = re.compile(r"[\"'](?P<text>\s*)[\"']")
_WORD_PART = re.compile(r"[\w$]")
_SPACE = re.compile(r"\s*")
# HC-AI | ticket: FDD-TOOL-CODEMAP
# What follows a variable that is declared, and the parts of `{ "a": b, ...c }`
_DECLARED = re.compile(r"\s*(?:=(?![=>])|:)")
_DECLARED_NAME = re.compile(rf"(?P<name>{_NAME})\s*(?:=(?![=>])|[:!,;]|\n|\Z)")
_NAME_IN_PATTERN = re.compile(rf"(?:\.\.\.\s*)?(?P<name>{_NAME})")
_KEY_IN_PATTERN = re.compile(r"(?:[\w$]+|\"[^\"\n]*\"|'[^'\n]*'|\[[^\]\n]*\])\s*:\s*")
# A "{" after one of these belongs to a return type, not to the function body
_TYPE_AHEAD = re.compile(r"(?:[:|&<,(\[?]|=>|\b(?:is|extends|keyof|readonly))\s*\Z")

_OPENING = {")": "(", "]": "[", "}": "{"}
_BRACKETS = re.compile(r"[(){}\[\]<>]")
# JSX: `<Name`, `<Name<Props>`, `<>`, and `</Name>`
_TAG = re.compile(r"<(?P<name>(?:[A-Za-z_$][\w$.:-]*)?)(?:<[^<>(){}]*>)?(?=[\s/>{]|\Z)")
_END_TAG = re.compile(r"</\s*(?P<name>[\w$.:-]*)\s*>")
# An element is a value: it stands where one is expected
_VALUE_AHEAD = re.compile(
    r"(?:[(\[{},;=?:&|!]|=>|\b(?:return|default|yield|case))\s*\Z|\A\s*\Z"
)
# Type arguments belong to a call, `new X<A, B>()`, or a cast, `x as Map<A, B>`
_CALLED = re.compile(r"\s*(?:\?\.)?[(`]")
_CAST = re.compile(r"\b(?:as|satisfies)\s+[\w$.]+\Z")


class FunctionValue(NamedTuple):
    """A function written as a value; positions are offsets in the file's code."""

    name: str
    owner: str  # "App" for a method of `const App = { ... }`, else ""
    on_window: bool
    depth: int  # open braces around the statement
    start: int
    body: int  # after the "(" of the parameters, or after the arrow of `x => ...`
    end: int
    is_arrow: bool = False  # it has no `this` of its own
    is_setter: bool = False
    object_span: tuple[int, int] = (0, 0)  # where the braces of ``owner`` are
    is_mixed: bool = False  # ``owner`` takes in what another object has


class Segment(NamedTuple):
    """A line of the file, or a part of one that holds a function value."""

    line_number: int
    code: str
    calls: str
    offset: int
    value: FunctionValue | None  # the function that starts here


# HC-AI | ticket: FDD-TOOL-CODEMAP
class Member(NamedTuple):
    """What an object has under one name, as far as it can be a function."""

    start: int
    listed: str = ""  # the variable it is; "" for a function written there
    at: int = 0  # where that variable is named


class ObjectValue(NamedTuple):
    """An object assigned to a variable or `window`."""

    name: str
    at: int  # where the variable is named
    on_window: bool
    depth: int
    is_constant: bool  # `const`: no other value can be assigned
    members: dict[str, Member]


class _Property(NamedTuple):
    start: int
    name: str  # "" for `...other`, `[key]: x` and `"key": x`
    value: int  # where the value starts, or the parameters of `save() {}`
    span: tuple[int, int, bool] | None  # the function that is the whole value
    is_method: bool = False  # `save() {}`
    is_setter: bool = False


def object_values(reader: _Reader) -> list[ObjectValue]:
    """Every `const App = { ... }` and `window.App = { ... }`."""
    code = reader.code
    objects: list[ObjectValue] = []
    depth = position = 0
    for match in reader.assignments():
        depth += code.count("{", position, match.start())
        depth -= code.count("}", position, match.start())
        position = match.start()
        if code.startswith("{", match.end()):
            on_window = match["window"] is not None
            members = reader.object_members(match.end())
            is_constant = match["target"].split()[-1] == "const"
            place = match["name"], match.start("name"), on_window, depth
            objects.append(ObjectValue(*place, is_constant, members))
    return objects


def function_values(code: str, reader: _Reader | None = None) -> list[FunctionValue]:
    """Every function assigned to a variable or `window`, and object methods.

    `const f = () => ...` is not listed: the line rules of the parser find it.
    """
    reader = reader or _Reader(code)
    values: list[FunctionValue] = []
    depth = position = 0
    for match in reader.assignments():
        depth += code.count("{", position, match.start())
        depth -= code.count("}", position, match.start())
        position = match.start()
        name = match["name"]
        on_window = match["window"] is not None
        if code.startswith("{", match.end()):
            for method in reader.object_methods(name, match.end()):
                values.append(method._replace(on_window=on_window, depth=depth))
            continue
        if not on_window and not _FUNCTION_VALUE.match(code, match.end()):
            continue
        span = reader.function_span(match.end(), in_object=False)
        if span:
            start = match.start("target")
            values.append(FunctionValue(name, "", on_window, depth, start, *span))
    return sorted(values, key=lambda value: value.start)


def expression_ends(text: str, next_text: str) -> bool:
    """True when a bracket-balanced expression stops at the end of ``text``.

    ``next_text`` is the following line, stripped. Code written without
    semicolons relies on this: the expression goes on only if this line
    ends, or the next one starts, with an operator.
    """
    stripped = text.strip()
    if stripped.endswith(";"):
        return True
    if stripped.endswith(_CONTINUATION_ENDINGS):
        return False
    return not next_text.startswith(_CONTINUATION_STARTS)


class _Reader:
    """Finds where functions, brackets and JSX elements of a file end.

    The file is read once, and every opening bracket is noted with the place where
    reading goes on after it. What a bracket holds is then never read twice.
    """

    def __init__(self, code: str, source: str = "") -> None:
        self.code = code
        self._source = source  # the same with its strings, for `"key": x`
        self._after: dict[int, int] = {}  # "(", "[", "{" or "<" of JSX -> its end
        self._closers: set[int] = set()  # brackets that close another one
        self._never_closed: set[int] = set()
        self._assignments: list[re.Match[str]] | None = None
        self._pair_brackets()

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def assignments(self) -> list[re.Match[str]]:
        """Every `const name = ` and `window.name = `."""
        if self._assignments is None:
            self._assignments = list(_ASSIGNMENT.finditer(self.code))
        return self._assignments

    def times_assigned(self) -> Counter[str]:
        """How often each variable gets a value; `window.App = App` is none."""
        return Counter(
            match["name"]
            for match in self.assignments()
            if not (match["window"] and self.is_itself(match["name"], match.end()))
        )

    def is_itself(self, name: str, value: int) -> bool:
        """True when the variable ``name`` is all of the value that starts here."""
        end = value + len(name)
        if self.code[value:end] != name or _WORD_PART.match(self.code, end):
            return False
        return not _GOES_ON.match(self.code, end)

    def _pair_brackets(self) -> None:
        """Fill ``_after``. Text between JSX tags can hold any lone bracket."""
        code = self.code
        ended = {match["name"] for match in _END_TAG.finditer(code)}
        # innermost last: (bracket, "tag" or "text", position, name of the element)
        stack: list[tuple[str, int, str]] = []
        position = 0
        while found := _BRACKETS.search(code, position):
            at, char = found.start(), found[0]
            position = at + 1
            inside, start, name = stack[-1] if stack else ("", 0, "")
            in_jsx = inside in ("tag", "text")
            if char == "}":
                self._end_block(stack, at)
            elif char == "{":
                stack.append((char, at, ""))
            elif char == "<" and inside != "tag":
                end_tag = _END_TAG.match(code, at) if in_jsx else None
                tag = None if end_tag else _TAG.match(code, at)
                if end_tag:
                    position = end_tag.end()
                    self._end_element(stack, end_tag["name"], position)
                elif tag and (in_jsx or self._value_ahead(at)):
                    stack.append(("tag", at, tag["name"]))
                    position = tag.end()
            elif char == ">" and inside == "tag":
                stack.pop()
                if code[at - 1] == "/":
                    self._after[start] = position
                elif name in ended:
                    stack.append(("text", start, name))
                # else these were type parameters: `<T>(x: T) => ...`
            elif in_jsx or char in "<>":
                continue
            elif char in "([":
                stack.append((char, at, ""))
            elif inside == _OPENING[char]:
                stack.pop()
                self._closers.add(at)
                self._after[start] = position
        for inside, start, _ in stack:
            if inside in ("(", "[", "{"):
                self._after[start] = len(code)
                self._never_closed.add(start)

    def _end_block(self, stack: list[tuple[str, int, str]], at: int) -> None:
        """A "}" also ends whatever is still open inside its block."""
        depth = len(stack)
        while depth and stack[depth - 1][0] != "{":
            depth -= 1
        if not depth:
            return
        self._after[stack[depth - 1][1]] = at + 1
        self._closers.add(at)
        del stack[depth - 1 :]

    def _end_element(
        self, stack: list[tuple[str, int, str]], name: str, end: int
    ) -> None:
        depth = len(stack)
        while depth and stack[depth - 1][0] == "text":
            depth -= 1
            if stack[depth][2] == name:
                self._after[stack[depth][1]] = end
                del stack[depth:]
                return

    def _value_ahead(self, at: int) -> bool:
        """True when what stands before ``at`` is followed by a value."""
        return bool(_VALUE_AHEAD.search(self.code[self._before(at) : at]))

    def _before(self, at: int) -> int:
        """A place a word or so before ``at``, over any space in between."""
        while at and self.code[at - 1].isspace():
            at -= 1
        return max(at - 10, 0)

    # ── where things end ─────────────────────────────────────────────
    def closing(self, start: int, stop_at: str = "", until: int | None = None) -> int:
        """Index of the bracket that closes the one ``start`` is inside of.

        A character of ``stop_at`` outside inner brackets ends the search too.
        The result is ``until``, or ``len(code)``, when nothing does.
        """
        code = self.code
        until = len(code) if until is None else until
        pattern = _STOPS[stop_at]
        position = start
        while found := pattern.search(code, position, until):
            at, char = found.start(), found[0]
            position = at + 1
            if char in stop_at:
                return at
            if char in _OPENING:
                if at in self._closers:
                    return at
            elif at in self._after:
                position = self._after[at]
            elif char == "<" and "," in stop_at:
                position = self.type_arguments_end(at) or position
        return until

    def is_closed(self, opening: int) -> bool:
        return opening in self._after and opening not in self._never_closed

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def end_of(self, opening: int) -> int:
        """Where reading goes on after the bracket at ``opening``; 0 if unknown."""
        return self._after[opening] if self.is_closed(opening) else 0

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def brackets(self) -> list[tuple[int, int]]:
        """(start, end) of every bracket and JSX element, in order."""
        return sorted(self._after.items())

    def body_end(self, start: int) -> int:
        """Where the block or the expression that starts here ends."""
        first = self.skip_space(start)
        if self.code.startswith("{", first):
            return self._after.get(first, len(self.code))
        return self.statement_end(first)

    def typed_body_end(self, colon: int) -> int:
        """The same after `(x): Type {` and `(x): Type =>`; without a body, the
        place itself."""
        code = self.code
        position = self.skip_space(colon) + 1
        ends = [colon]
        for _ in range(_MAX_TYPE_PARTS):
            found = _TYPE_PARTS.search(code, position, position + _MAX_TYPE_GAP)
            if not found and position + _MAX_TYPE_GAP < len(code):
                return len(code)  # too long to tell
            if not found or found[0] == ";" or found.start() in self._closers:
                break
            at, position = found.start(), found.end()
            if found[0] == "=>":
                ends.append(self.body_end(position))
            elif found[0] in ("(", "["):
                position = self._after.get(at, position)
            elif found[0] == "{":
                position = self._after.get(at, len(code))
                ends.append(position)
                if not _TYPE_AHEAD.search(code[self._before(at) : at]):
                    break
                if not _TYPE_GOES_ON.match(code, position):
                    break  # the next declaration
        else:
            return len(code)
        return max(ends)

    def type_arguments_end(self, start: int) -> int:
        """Where `<A, B>` of `get<A, B>(` or `x as Map<A, B>` ends, else 0."""
        code = self.code
        if not start or not (code[start - 1].isalnum() or code[start - 1] in "_$"):
            return 0
        depth, position = 1, start + 1
        for _ in range(40):
            found = _TYPE_PARTS.search(code, position)
            if not found or found[0] in (")", "]", "}", ";", "&&", "||"):
                return 0
            position = found.end()
            if found[0] == "<":
                depth += 1
            elif found[0] == ">":
                depth -= 1
            elif found[0] != "=>":
                position = self._after.get(found.start(), position)
            if not depth:
                break
        if depth:
            return 0
        is_cast = _CAST.search(code[max(start - 80, 0) : start])
        return position if is_cast or _CALLED.match(code, position) else 0

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def declared(self, start: int) -> set[str]:
        """`a` and `c` of `const a = f(1, 2), { b: c } = x`; "const" ends at ``start``.

        It is rather one name too many, as `B` of `const a: Map<A, B, C> = x`.
        """
        code, names = self.code, set()
        end = self.statement_end(start)
        counted = start
        while code.count("`", counted, end) % 2:  # a template literal has line breaks
            closed = code.find("`", end)
            if closed < 0:
                end = len(code)
                break
            counted, end = closed + 1, self.statement_end(closed)
        while start < end:
            start = self.skip_space(start)
            is_pattern = code.startswith(("{", "["), start) and start in self._after
            if is_pattern and _DECLARED.match(code, self._after[start]):
                names |= self._names_in_pattern(start)
            elif found := _DECLARED_NAME.match(code, start):
                names.add(found["name"])
            start = self.closing(start, ",", end) + 1
        return names

    def _names_in_pattern(self, opening: int) -> set[str]:
        """`a`, `c`, `d` and `e` of `{ a = 1, b: c, x: [d], ...e }`."""
        code, names = self.code, set()
        position = opening
        while position < len(code) and code[position] in "{[,":
            start = self.skip_space(position + 1)
            key = _KEY_IN_PATTERN.match(code, start) if code[opening] == "{" else None
            start = key.end() if key else start
            if code.startswith(("{", "["), start):
                names |= self._names_in_pattern(start)
            elif found := _NAME_IN_PATTERN.match(code, start):
                names.add(found["name"])
            position = self.closing(start, ",")
        return names

    def skip_space(self, start: int) -> int:
        match = _SPACE.match(self.code, start)
        return match.end() if match else start

    # ── functions ────────────────────────────────────────────────────
    def object_methods(self, owner: str, opening: int) -> list[FunctionValue]:
        """The functions that are direct properties of the object at ``opening``.

        Functions inside a property's own object or in the arguments of a call
        (`save: debounce(() => ...)`) are not methods of ``owner``.
        """
        code = self.code
        if not self._is_object(opening):
            return []
        object_span = (opening, self._after[opening])
        methods: list[FunctionValue] = []
        is_mixed = False
        for prop in self._properties(opening):
            is_mixed = is_mixed or _TAKES_IN.match(code, prop.start) is not None
            if prop.name and prop.span:
                value = FunctionValue(
                    prop.name, owner, False, 0, prop.start, *prop.span
                )
                value = value._replace(
                    is_setter=prop.is_setter, object_span=object_span
                )
                methods.append(value)
        return [method._replace(is_mixed=is_mixed) for method in methods]

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def object_members(self, opening: int) -> dict[str, Member]:
        """The functions that the object at ``opening`` surely has, by name.

        The last of several properties with one name counts, and nothing before
        `...other`, `[key]: x` or `"key": x`, which may put something else there.
        """
        members: dict[str, Member] = {}
        if not self._is_object(opening):
            return members
        code = self.code
        for prop in self._properties(opening):
            if not prop.name:
                if code.startswith(("...", "["), prop.start):
                    members.clear()
                quoted = _QUOTED.match(code, prop.start)
                if quoted:
                    members.pop(self._source[slice(*quoted.span("text"))], None)
                continue
            if prop.is_setter:
                continue
            members.pop(prop.name, None)
            if prop.span:
                members[prop.name] = Member(prop.start)
                continue
            listed = None if prop.is_method else _LISTED.match(code, prop.value)
            if listed:
                place = prop.start, listed["name"], prop.value
                members[prop.name] = Member(*place)
        return members

    def _is_object(self, opening: int) -> bool:
        """False for broken code, where no end can be told, and `{ ... }[name]`."""
        if not self.is_closed(opening):
            return False
        return not _GOES_ON.match(self.code, self._after[opening])

    def _properties(self, opening: int) -> Iterator[_Property]:
        """What stands between the commas of the object at ``opening``."""
        code = self.code
        position = opening
        while position < len(code) and code[position] in "{,":
            start = position = self.skip_space(position + 1)
            prop = _PROPERTY.match(code, start)
            method = None if prop else _SHORT_METHOD.match(code, start)
            found = _Property(start, "", start, None)
            if prop:
                span = self.function_span(prop.end(), in_object=True)
                found = _Property(start, prop["name"], prop.end(), span)
            elif method:
                end = self._block_end(method.end())
                is_setter = method["setter"] is not None
                body = (method.end(), end, False) if end > 0 else None
                place = start, method["name"], method.end()
                found = _Property(*place, body, True, is_setter)
            elif listed := _LISTED.match(code, start):
                found = _Property(start, listed["name"], start, None)
            yield found
            if found.span:
                position = found.span[1]
            position = self.closing(position, ",")

    def function_span(
        self, start: int, in_object: bool
    ) -> tuple[int, int, bool] | None:
        """(body, end, is an arrow) of the function that is the whole value."""
        code = self.code
        head = _FUNCTION_VALUE.match(code, start)
        if head:
            end = self._block_end(head.end())
            if end < 0:
                return None
            bind = _BIND.match(code, end)
            value_end = self.closing(bind.end()) + 1 if bind else end
            if _GOES_ON.match(code, value_end):
                return None
            return head.end(), end, False
        head = _ARROW_VALUE.match(code, start)
        if not head:
            return None
        arrow = head.end()
        if head["params"]:
            arrow = self._arrow_end(self.closing(head.end()) + 1)
            if arrow < 0:
                return None
        first = self.skip_space(arrow)
        if code.startswith("{", first):
            if not self.is_closed(first):
                return None
            end = self._after[first]
        elif in_object:
            end = self.closing(first, ",")
        else:
            end = self.statement_end(first)
        while end > arrow and code[end - 1 : end].isspace():
            end -= 1
        return head.end(), min(end, len(code)), True

    def _arrow_end(self, position: int) -> int:
        """After the "=>" that follows ")" or a return type, `): T =>`, else -1."""
        code = self.code
        arrow = start = self.skip_space(position)
        if code.startswith(":", start):
            arrow = code.find("=", start)
            if not code[start + 1 : max(arrow, 0)].strip():
                return -1
        return arrow + 2 if arrow >= 0 and code.startswith("=>", arrow) else -1

    def _block_end(self, params: int) -> int:
        """Where the body ends of the function whose parameters start at ``params``.

        -1 when no body follows the parameters, as in a call.
        """
        code = self.code
        position = self.skip_space(self.closing(params) + 1)
        if not code.startswith(("{", ":"), position):
            return -1
        while True:
            brace = code.find("{", position)
            if brace < 0 or not self.is_closed(brace):
                return -1
            if not _TYPE_AHEAD.search(code[max(position, self._before(brace)) : brace]):
                return self._after[brace]
            position = self._after[brace]

    def statement_end(self, start: int) -> int:
        """Where the expression at ``start`` ends, with or without a ";"."""
        code = self.code
        position = text_end = start  # where the text ends that was read so far
        end = self.closing(start, ";\n")
        while code.startswith("\n", end):
            at = end
            while at > position and code[at - 1].isspace():
                at -= 1
            text_end = at if at > position else text_end
            following = code.find("\n", end + 1)
            next_line = code[end + 1 : following if following > 0 else None]
            last = code[max(text_end - 10, start) : text_end]
            if expression_ends(last, next_line.strip()):
                break
            position = end + 1
            end = self.closing(position, ";\n")
        return end


_STOPS = {
    stop_at: re.compile(rf"[(){{}}\[\]<{stop_at}]") for stop_at in ("", ",", ";", ";\n")
}
_MAX_TYPE_PARTS = 60  # brackets and arrows that a return type may have
_MAX_TYPE_GAP = 1000  # characters between two of them
_TYPE_GOES_ON = re.compile(r"\s*(?:[{|&\[>,)?:]|=>|(?:extends|is)\b)")
_TYPE_PARTS = re.compile(r"=>|&&|\|\||[<>(){}\[\];]")


def segments(
    cleaned: list[tuple[str, str]], values: list[FunctionValue]
) -> list[Segment]:
    """The lines of a file, cut where a function value starts and ends.

    The parser reads the file segment by segment, so several methods written
    on one line are told apart like methods written on their own lines.
    """
    starts = {value.start: value for value in values}
    cuts = sorted({at for v in values for at in (v.start, v.body, v.end)})
    result: list[Segment] = []
    offset = 0
    for number, (code, calls) in enumerate(cleaned, start=1):
        first = bisect_left(cuts, offset + 1)
        last = bisect_left(cuts, offset + len(code))
        columns = [0, *(cut - offset for cut in cuts[first:last]), len(code)]
        for left, right in zip(columns, columns[1:]):
            part = Segment(
                number,
                code[left:right],
                calls[left:right],
                offset + left,
                starts.get(offset + left),
            )
            if len(columns) == 2 or part.code.strip() or part.calls.strip():
                result.append(part)
        offset += len(code) + 1
    return result
