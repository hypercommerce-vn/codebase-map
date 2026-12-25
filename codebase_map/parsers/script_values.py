# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-103: places in a script that name a function without calling it.

    <button onClick={save}>        rows.map(save)        useQuery({ queryFn: api.load })

Whoever hands a function on uses it. The same word can also be a key, a parameter, a
type or text, and a link to a function that is not meant there would be taken for a
fact. So this goes by what surely makes a value of the place: what stands before it,
up to the call, the assignment or the `return` that gets it. Anything else is left
alone, and ``impact`` goes on to report the place as a name it cannot explain.
"""

from __future__ import annotations

import re
from typing import Iterator, NamedTuple

from codebase_map.parsers.function_values import _NAME, _Reader
from codebase_map.parsers.script_scopes import Scopes

# `save`, `api.save` and `window.api.save`, but not the end of `store.api.save`
_USE = re.compile(
    r"(?:(?<![\w$.#])|(?<=\.\.\.))(?P<window>(?:window|globalThis)\s*\??\.\s*)?"
    rf"(?P<name>{_NAME})(?:\s*\??\.\s*(?P<member>{_NAME}))?"
)
_IS_RUN = re.compile(r"\s*\(")
_OF_FUNCTION = ("bind", "call", "apply")  # `save.bind(null)`
_CAST = re.compile(r"(?:as|satisfies)\b")
_COMPARED = re.compile(r"(?:in|instanceof)\b")
_WORD_CHAR = re.compile(r"[\w$]")
_OPERATORS = ("===", "!==", "...", "=>", "||", "&&", "??", "?.", "==", "!=", "<=", ">=")
_OPERATORS += ("++", "--")

_TESTS = ("if", "while", "for", "switch", "with", "catch")
_GIVES = ("return", "yield")
# Words before a "(" or a "[" that call nothing, and hand nothing on either
_KEYWORDS = frozenset(
    "typeof void delete await case throw else do new instanceof function async as"
    " satisfies extends keyof is let const var".split()
)
# What cannot be inside of a condition, so that it starts after one of these
_STARTS = frozenset(
    "const let var class case default return yield if else do while for switch try"
    " throw export import".split()
)
_JOINS_NEXT = frozenset(
    "typeof await new void delete async in of instanceof as satisfies keyof is"
    " function".split()
)
_JOINS_LAST = ("as", "satisfies", "in", "of", "instanceof", "is")
_TYPE_ALIAS = re.compile(r"\btype\s+[\w$]+\s*(?:<[^;]*>)?\s*\Z")
_EXPORTS = re.compile(r"(?<![\w$.])(?:module\s*\.\s*)?exports(?:\s*\.\s*[\w$]+)?\s*\Z")

# Where the function runs for the code that names it
_LOWER_TAG = re.compile(r"<[a-z][\w-]*(?=[\s/>])")
_ATTRIBUTE = re.compile(r"\s[\w$:-]+\s*=\s*\Z")
_RUNS_FIRST = re.compile(
    r"\.\s*(?P<method>map|filter|forEach|find|findIndex|some|every|flatMap|sort|reduce"
    r"|then|catch|finally)\s*\Z"
    r"|(?:(?<![\w$.#])|(?<![\w$.#])(?:window|globalThis)\s*\.\s*)"
    r"(?P<timer>setTimeout|setInterval|requestAnimationFrame|queueMicrotask)\s*\Z"
)
_RUNS_SECOND = re.compile(r"\.\s*(?P<method>addEventListener|removeEventListener)\s*\Z")
# What makes a method or a function of a name, where the name is followed by it
_GIVEN = re.compile(
    r"\s*(?:=(?![=>])|\??\s*:)\s*"
    r"(?!\d|[\"'`\[]|(?:new|true|false|null|undefined|string|number|boolean)\b)"
)
_PUT = re.compile(r"\s*=(?![=>])")
_WITH_BODY = re.compile(
    r"\s*(?:<[^<>()]*>\s*)?\((?:[^()]|\([^()]*\)){0,400}\)\s*(?::[^{};=]{0,200})?\{"
)
_IN_LIST = re.compile(r"\s*[,}]")
_QUOTED_KEY = re.compile(r"[\"'`]\s*(?::|\]\s*=(?!=)|\]\s*\(|,\s*\{)")
_DECLARES = re.compile(r"\bfunction\s*\*?\s*\Z")
TAG = "<"  # what ``runs`` is for an attribute of `<button>`

_FAR = 300  # how much of the text before a place the patterns look at
_NEAR = 24  # the same, for one word
_LONGEST_TEXT = 100_000  # of a string or a template literal
_MAX_LEVELS = 60  # brackets around a place
_MAX_TOKENS = 200  # of a condition


class Handed(NamedTuple):
    """A name that stands for its value; positions are offsets in the code."""

    name: str
    at: int
    receiver: str  # "api" for `api.save`
    runs: str  # what runs the function there: ``TAG``, "map", ... or ""


def values_in(
    reader: _Reader, scopes: Scopes, names: set[str], receivers: set[str]
) -> Iterator[Handed]:
    """The places where one of ``names``, or a member of ``receivers``, is a value.

    What the name stands for there is not looked at, except that a variable which
    the place itself declares is left out.
    """
    places = _Places(reader, scopes)
    for use in _USE.finditer(reader.code) if names or receivers else ():
        name, member, at = use["name"], use["member"], use.start("name")
        if member in _OF_FUNCTION and _IS_RUN.match(reader.code, use.end()):
            if name in names and not use["window"] and not scopes.in_element(at):
                yield Handed(name, at, "", "")
        elif member:
            if name in receivers and places.is_value(use.start(), use.end()):
                yield Handed(member, use.start("member"), name, "")
        elif name in names and not use["window"]:
            if places.is_value(at, use.end()) and scopes.variable(name, at) != at:
                yield Handed(name, at, "", places.runs(at, use.end()))


class _Places:
    """Tells what an expression is part of, by reading the code before it."""

    def __init__(self, reader: _Reader, scopes: Scopes) -> None:
        self._reader = reader
        self._scopes = scopes
        self._code = reader.code
        # the closing bracket, or the ">" that ends an element -> where it starts
        self._openers = {end - 1: start for start, end in reader.brackets()}
        self._answers: dict[int, bool] = {}  # start of a bracket -> is it a value
        self._lists: dict[int, int] = {}  # a "," -> what ``_list_around`` says

    def is_value(self, start: int, end: int) -> bool:
        """True when what stands from ``start`` to ``end`` is surely handed on."""
        following = self._following(end)
        if following is None or self._scopes.in_element(start):
            return False
        if following == ":" and not self._is_after_question(start):
            return False  # a key, a label or `case save:`
        return self._is_handed_on(start, following)

    # ── tokens ───────────────────────────────────────────────────────
    def _following(self, end: int) -> str | None:
        """The character after a name that stands for its value there, else None."""
        code = self._code
        at = self._reader.skip_space(end)
        if code.startswith("!", at) and not code.startswith("!=", at):
            end, at = at + 1, self._reader.skip_space(at + 1)
        char = code[at : at + 1]
        if not char or char in "),]};:" or code.startswith(("||", "??"), at):
            return char
        if _CAST.match(code, at):
            return "a"
        is_word = char.isalnum() or char in "_$\"'@#{"
        if is_word and "\n" in code[end:at] and not _COMPARED.match(code, at):
            return "\n"  # the next statement
        return None

    def _before(self, at: int) -> tuple[str, int]:
        """The token before ``at`` and where it starts.

        A closing bracket stands for all it closes, and `"` for a whole string.
        """
        code = self._code
        while at and code[at - 1].isspace():
            at -= 1
        if not at:
            return "", 0
        char = code[at - 1]
        if char.isalnum() or char in "_$":
            start = at - 1
            while start and (code[start - 1].isalnum() or code[start - 1] in "_$"):
                start -= 1
            return code[start:at], start
        if char in "\"'`":
            start = code.rfind(char, max(at - _LONGEST_TEXT, 0), at - 1)
            return ('"', start) if start >= 0 else ("", 0)
        for operator in _OPERATORS:
            if code.endswith(operator, 0, at):
                return operator, at - len(operator)
        return char, self._openers.get(at - 1, at - 1)

    # ── what gets the value ──────────────────────────────────────────
    def _is_handed_on(self, start: int, following: str) -> bool:
        """True when the expression at ``start`` is a value that something gets.

        This goes from bracket to bracket outwards. Each is as much a value as the
        first one inside, so the answer is noted for all of them.
        """
        seen: list[int] = []
        answer = self._look_outwards(start, following, seen)
        for bracket in seen:
            self._answers[bracket] = answer
        return answer

    def _look_outwards(self, start: int, following: str, seen: list[int]) -> bool:
        code = self._code
        is_name = True  # it is the name itself that stands at ``start``
        for _ in range(_MAX_LEVELS):
            token, at = self._before(start)
            opening = at
            if token == ",":
                opening = self._list_around(start)
                token = code[opening] if opening >= 0 else ""
            if token == "..." and not is_name:  # `run(...[save])`
                start = at
                continue
            if token in ("||", "??", "&&"):
                return not self._is_test(start)
            if token in _GIVES:
                return True
            if token == "default":
                return not is_name  # `export default save` only exports it
            if token == "?":
                return not self._is_type_condition(at)
            if token == "=":
                return self._is_assigned(at, following, is_name)
            listed = is_name and token in ("{", ":")
            if token == "=>":
                start = self._arrow_start(at)
                if start < 0:
                    return False
                is_name = False
                continue
            if token == ":":
                opening = self._object_of_key(at)
                if opening < 0:
                    return self._is_after_question(at)
            elif token in ("(", "["):
                found = (self._is_called if token == "(" else self._is_index)(opening)
                if found is not None:
                    return found
            elif token == "{":
                if self._scopes.in_element(opening):
                    return True  # `<Row onSave={save} />`
                if following not in (",", "}"):
                    return False
                if not (is_name or code.startswith("...", start)):
                    return False
            else:
                return False
            if listed and self._is_exports(opening):
                return False
            if opening in self._answers:
                return self._answers[opening]
            seen.append(opening)
            end = self._reader.end_of(opening)
            if not end or not self._is_expression(opening, end):
                return False
            after = self._reader.skip_space(end)
            following = code[after : after + 1]
            if token == "(" and following == "(":
                return True  # `(save || load)(row)`
            start, is_name = opening, False
        return False

    def _is_exports(self, opening: int) -> bool:
        """True for the braces of `module.exports = { save, all: [load] }`: here
        `load` is a value, and `save` is not."""
        token, at = self._before(opening)
        far = max(at - _FAR, 0)
        return token == "=" and bool(_EXPORTS.search(self._code, far, at))

    def _is_expression(self, opening: int, end: int) -> bool:
        """False for brackets of parameters, a pattern or a block."""
        code = self._code
        at = self._reader.skip_space(end)
        if code.startswith("=>", at):
            return False
        if code.startswith("{", at) and "\n" not in code[end:at]:
            return False
        if code.startswith("=", at) and not code.startswith("==", at):
            return False
        return code[opening] != "{" or self._before(opening)[0] != "=>"

    def _is_called(self, opening: int) -> bool | None:
        """What a "(" makes of what is in it; None when it only groups."""
        code = self._code
        token, at = self._before(opening)
        if _WORD_CHAR.match(token):
            before = self._before(at)[0]
            if before in (".", "?.") or token in _GIVES or token == "default":
                return True  # `request.catch(save)` is a call too
            if token in _TESTS or token in _KEYWORDS:
                return False
            return before != "function"
        if token in (")", "]", "?.", '"'):
            return True
        if token == ">":  # `useState<Row>(save)`
            return code[opening - 1] == ">"
        if token == "!":  # `run!(save)`, and `!(save)`
            return at > 0 and bool(
                _WORD_CHAR.match(code[at - 1]) or code[at - 1] in ")]"
            )
        return False if token == "}" else None

    def _is_index(self, opening: int) -> bool | None:
        """The same for a "[": `rows[save]` looks something up."""
        token, _ = self._before(opening)
        if _WORD_CHAR.match(token):
            return token in _GIVES or token in ("default", "of", "in")
        return False if token in (")", "]", "}", "?.", '"', "!", ">") else None

    def _is_test(self, start: int) -> bool:
        """True in `if (a && save)`."""
        opening = self._scopes.opening(start)
        if opening < 0 or self._code[opening] != "(":
            return False
        return self._before(opening)[0] in _TESTS

    def _is_assigned(self, at: int, following: str, is_name: bool) -> bool:
        """True when the "=" at ``at`` gives a value to something."""
        code = self._code
        far = max(at - _FAR, 0)
        if code.endswith(tuple("=!<>+-*/%^|&?~"), 0, at):
            if not code.endswith(("||", "&&", "??"), 0, at):
                return False
        if _TYPE_ALIAS.search(code, far, at):
            return False
        if is_name and _EXPORTS.search(code, far, at):
            return False
        # `<T = [Row]>`, and `<T = Row, U = Card>` where a "," comes next
        if following == ">":
            return False
        return following != "," or self._list_around(at) != _IN_TYPES

    def _arrow_start(self, arrow: int) -> int:
        """Where `(a, b) => ` or `async a => ` starts; -1 when it may be a type."""
        token, at = self._before(arrow)
        if not (token == ")" or _WORD_CHAR.match(token)):
            return -1
        word, start = self._before(at)
        return start if word == "async" else at

    def _object_of_key(self, colon: int) -> int:
        """The "{" of `{ a: 1, save: ` when the ":" follows a key, else -1."""
        token, at = self._before(colon)
        if not (_WORD_CHAR.match(token) or token in ('"', "]")):
            return -1
        before, opening = self._before(at)
        if before == ",":
            opening = self._list_around(at)
        elif before != "{":
            return -1
        return opening if opening >= 0 and self._code[opening] == "{" else -1

    # ── lists and conditions ─────────────────────────────────────────
    def _list_around(self, start: int) -> int:
        """The bracket of the list that has an element at ``start``.

        ``_IN_TYPES`` in `Map<string, Row>`, and -1 outside of brackets.
        """
        code = self._code
        passed: list[int] = []
        result, position, closed = _NO_LIST, start, 0
        while position:
            token, at = self._before(position)
            if token in ("(", "[", "{"):
                result = at
                break
            if token in ("", ";"):
                break
            if token == ",":
                if at in self._lists:
                    result = self._lists[at]
                    break
                passed.append(at)
            elif token == ">" and code[at] == ">":
                closed += 1
            elif token == "<" and at and not code[at - 1].isspace():
                if not closed:
                    result = _IN_TYPES
                    break
                closed -= 1
            position = at
        for comma in passed:
            self._lists[comma] = result
        return result

    def _is_after_question(self, position: int) -> bool:
        """True when a "?" of `a ? b : c` is open at ``position``."""
        waiting = 0
        for token, at in self._condition_before(position):
            if token == ":":
                waiting += 1
            elif token == "?":
                after = self._reader.skip_space(at + 1)
                if self._code[after : after + 1] in tuple(":),;=}"):
                    return False  # `(a?: Row)`
                if not waiting:
                    return not self._is_type_condition(at)
                waiting -= 1
        return False

    def _is_type_condition(self, question: int) -> bool:
        """True for the "?" of `T extends Row ? Card : never`."""
        return any(token == "extends" for token, _ in self._condition_before(question))

    def _condition_before(self, position: int) -> Iterator[tuple[str, int]]:
        """The tokens before ``position`` that can be of one expression with it.

        Two values with no operator between them belong to two statements.
        """
        last = ""  # the token after this one, if that is a value
        for _ in range(_MAX_TOKENS):
            token, at = self._before(position)
            if token in ("", ",", ";", "(", "[", "{", "="):
                return
            if token in _STARTS and self._before(at)[0] not in (".", "?."):
                return
            is_word = bool(_WORD_CHAR.match(token))
            is_value = is_word or token in ('"', ")", "]", "}")
            is_value = is_value or (token == ">" and self._code[at] == "<")
            if is_value and last and not self._goes_with(token, last, position):
                return
            yield token, at
            if token != "!":
                last = token if is_value else ""
            position = at

    def _goes_with(self, token: str, last: str, position: int) -> bool:
        """True for `run (x)`, `typeof x` and `x as Row`, but not `a b`."""
        if token in _JOINS_NEXT or last in _JOINS_LAST or "extends" in (token, last):
            return True
        if last in (")", "]"):
            return token != "}"
        if last == "}":
            return token == ")"  # `function (a) {}`
        return last == '"' and not self._code[position - 1].isspace()

    # ── what runs it ─────────────────────────────────────────────────
    def runs(self, start: int, end: int) -> str:
        """What runs the function that stands there alone, if that is certain.

        ``TAG`` for an attribute of an element of the page, or the name of a method.
        """
        code = self._code
        after = self._reader.skip_space(end)
        following = code[after : after + 1]
        token, at = self._before(start)
        far = max(at - _FAR, 0)
        if token == "{" and following == "}":
            element = self._scopes.opening(at)
            is_tag = element >= 0 and _LOWER_TAG.match(code, element)
            return TAG if is_tag and _ATTRIBUTE.search(code, far, at) else ""
        if following not in (",", ")"):
            return ""
        if token == "(":
            found = _RUNS_FIRST.search(code, far, at)
            return (found["method"] or found["timer"]) if found else ""
        if token != ",":
            return ""
        for _ in range(_MAX_LEVELS):  # over the first argument
            token, at = self._before(at)
            if token in ("(", ",", "", ";"):
                break
        found = _RUNS_SECOND.search(code, max(at - _FAR, 0), at)
        return found["method"] if token == "(" and found else ""


_NO_LIST = -1
_IN_TYPES = -2


class OwnMethods:
    """The methods that the project itself may define, asked for with ``in``.

    `grid.sort(save)` runs `save` when `sort` is the one of arrays. A `sort` of the
    project may keep it, and not every one is in the graph: a method of an object that
    a function returns is not. So this looks at the text, and takes much for one.
    """

    def __init__(self, names: set[str], texts: list[str]) -> None:
        self._names = names  # of the functions in the graph
        self._texts = texts
        self._found: dict[str, bool] = {TAG: False}

    def __contains__(self, name: str) -> bool:
        if name not in self._found:
            self._found[name] = name in self._names or any(
                self._is_defined(name, text) for text in self._texts
            )
        return self._found[name]

    @staticmethod
    def _is_defined(name: str, text: str) -> bool:
        at = text.find(name)
        while at >= 0:
            start, at = at, at + len(name)
            before, after = text[max(start - 1, 0) : start], text[at : at + 1]
            is_part = _WORD_CHAR.match(before) or _WORD_CHAR.match(after)
            if is_part:
                pass
            elif before == ".":
                if _PUT.match(text, at):
                    return True
            elif before and before in "\"'`":
                if _QUOTED_KEY.match(text, at):
                    return True
            elif _GIVEN.match(text, at) or _WITH_BODY.match(text, at):
                return True
            elif _DECLARES.search(text, max(start - _NEAR, 0), start):
                return True
            elif _IN_LIST.match(text, at):
                if text[max(start - _NEAR, 0) : start].rstrip().endswith(("{", ",")):
                    return True
            at = text.find(name, at)
        return False
