# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-102: where a script makes a variable or a parameter of its own.

`import { save as put }` says what `put` stands for in a file, unless some function
has its own: `(put) => put(1)`. That one may be any function of the name, so
``impact`` has to know whether there is one. How far it reaches is not worked out:
one such place in the file is enough to doubt the others.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from typing import Optional

from codebase_map.parsers.typescript_parser import _CodeLines

_TOKEN = re.compile(r"[\w$]+|=>|[=!]==?|\.\.\.|\S")
_CLOSES = {")": "(", "]": "[", "}": "{"}
_VARIABLE = ("const", "let", "var")
_DECLARES = (*_VARIABLE, "function", "class", "enum", "namespace")
_MODIFIERS = ("private", "protected", "public", "readonly", "override")
# What stands before a name, or a pattern, in a list of parameters or a pattern
_LISTS = ("(", "[", "{", ",", ":", "...")
_LIST_GOES_ON = (",", ")", "]", "}", "=", ":", "?")
_TAKES_CONDITION = ("if", "while", "switch")
_WORD = re.compile(r"[\w$]+")
# What a type is made of, apart from words and what is in brackets
_IN_TYPE = (*"<>|&?:.,-\"'`", "=>")
# ... and the words that stand next to another one in it
_TYPE_WORDS = ("is", "asserts", "extends", "keyof", "typeof", "readonly", "infer")
_TYPE_WORDS += ("unique", "new", "abstract")
_ENDS_TYPE = (")", "]", "}", "'", '"', "`")
_STATEMENTS = (*_DECLARES, "return", "if", "for", "while", "switch", "throw", "try")
_MAX_TYPE = 400  # tokens in the type of what a function returns


class Bindings:
    """The code of one script as a list of tokens, and which brackets they are in."""

    def __init__(self, text: str) -> None:
        lines = text.split("\n")
        # comments and what is in strings are blank; the positions stay the same
        code = "\n".join(
            code.ljust(len(line))
            for line, (code, _) in zip(lines, _CodeLines.clean_all(lines))
        )
        self._starts: list[int] = []
        self._tokens: list[str] = []
        self._around: list[int] = []  # the token that opens the brackets, or -1
        self._closes: dict[int, int] = {}  # opening token -> closing token
        self._opens: dict[int, int] = {}  # and the other way round
        self._declared: list[bool] = []  # in `let a, b`, at the level of the `let`
        self._lists: dict[int, bool] = {}  # opening token -> see ``_is_list``
        for match in _TOKEN.finditer(code):
            self._starts.append(match.start())
            self._tokens.append(match.group())
        self._pair()

    def _pair(self) -> None:
        opened: list[int] = []
        count = {"(": 0, "[": 0, "{": 0}  # that are open
        declares = [False]  # for each level
        for position, token in enumerate(self._tokens):
            opener = _CLOSES.get(token)
            if opener and count[opener]:
                # one that is not closed is text in JSX: `<p>1) save</p>`
                while True:
                    start = opened.pop()
                    declares.pop()
                    count[self._tokens[start]] -= 1
                    if self._tokens[start] == opener:
                        break
                self._closes[start] = position
                self._opens[position] = start
            elif token in _VARIABLE:
                declares[-1] = True
            elif token == ";":
                declares[-1] = False
            self._around.append(opened[-1] if opened else -1)
            self._declared.append(declares[-1])
            if token in count:
                opened.append(position)
                declares.append(False)
                count[token] += 1

    def made_at(self, start: int) -> bool:
        """True when the name at ``start`` may be made here; also when in doubt."""
        position = bisect_left(self._starts, start)
        if position == len(self._starts) or self._starts[position] != start:
            return True  # the parser takes this for a string or a comment
        after = self._token(position + 1)
        before = self._token(self._before_decorators(position))
        if before in _DECLARES or after == "=>":
            return True
        if before == "*":
            return self._token(position - 2) == "function"
        if before == "," and self._declared[position]:
            return True
        if before not in _LISTS + _MODIFIERS or after not in _LIST_GOES_ON:
            return False
        opener = self._around[position]
        if after == "?" and self._token(position + 2) not in (":", ",", ")"):
            return False  # `(put ? 1 : 2)`
        if after == ":" and self._token(opener) != "(":
            return False  # a key
        if before == ":" and self._token(opener) != "{":
            return False  # `[on ? 1 : put]`
        return self._is_list(opener)

    def _token(self, position: int) -> str:
        return self._tokens[position] if 0 <= position < len(self._tokens) else ""

    def _before_decorators(self, position: int) -> int:
        """The token before a name and its decorators: `(@Body() put: Dto)`."""
        position = before = position - 1
        while True:
            position = self._opens.get(position, position + 1) - 1
            while self._token(position - 1) == ".":
                position -= 2
            if self._token(position - 1) != "@":
                return before
            position = before = position - 2

    def _is_list(self, opener: int) -> bool:
        """True when the brackets hold parameters, or are a pattern."""
        inside = []  # these are what the brackets around them are
        found: Optional[bool] = None
        while opener >= 0 and found is None:
            found = self._lists.get(opener)
            if found is None:
                found = self._kind(opener)
            inside.append(opener)
            opener = self._around[opener]
        self._lists.update(dict.fromkeys(inside, bool(found)))
        return bool(found)

    def _kind(self, opener: int) -> Optional[bool]:
        """See ``_is_list``; None when the brackets around these have to tell."""
        if opener not in self._closes:
            return True
        end = self._closes[opener]
        before, after = self._token(opener - 1), self._token(end + 1)
        if self._token(opener) == "(":
            if after == ":":
                return self._has_body(end + 2)
            return after == "=>" or (after == "{" and not self._is_value(opener))
        if before in _VARIABLE or after in ("of", "in"):
            return True
        if after == "=" and (before in _LISTS or not self._is_index(opener)):
            return True
        before = self._token(self._before_decorators(opener))
        return None if before in _LISTS else False

    def _is_index(self, opener: int) -> bool:
        """True for `rows[put] = 1`."""
        before = self._token(opener - 1)
        return self._token(opener) == "[" and (
            before in (")", "]") or _WORD.match(before) is not None
        )

    def _is_value(self, opener: int) -> bool:
        """True for `if (put) {` and `class A extends mix(put) {`."""
        position = opener - 1
        if self._token(position) in _TAKES_CONDITION:
            return True
        while self._token(position) == "." or self._token(position - 1) == ".":
            position -= 1
        return self._token(position - 1) == "extends"

    def _has_body(self, start: int) -> bool:
        """True for the type in `run(put): void {`; not for `on ? run(put) : null`."""
        position, before = start, ""
        generic = 0  # in how many `<...>`
        while position < min(start + _MAX_TYPE, len(self._tokens)):
            token = self._tokens[position]
            is_word = _WORD.match(token) is not None
            ended = before in _ENDS_TYPE or _WORD.match(before) is not None
            ended = ended or (before == ">" and not generic)
            if token == "=>":
                return True
            if token in _STATEMENTS and before != ".":  # `typeof Role.enum`
                return False
            if token == "{" and ended and before not in _TYPE_WORDS:
                return self._token(start) != "<"  # `on ? run(put) : <b>{a}</b>`
            if token in ("(", "[", "{"):
                if position not in self._closes:
                    return True
                position = self._closes[position]
                token = self._tokens[position]
            elif is_word and ended and not {token, before} & set(_TYPE_WORDS):
                return False  # the next statement
            elif not is_word and token not in _IN_TYPE:
                return False
            elif token == "," and not generic:
                return False
            generic = max(generic + {"<": 1, ">": -1}.get(token, 0), 0)
            position, before = position + 1, token
        return position < len(self._tokens)
