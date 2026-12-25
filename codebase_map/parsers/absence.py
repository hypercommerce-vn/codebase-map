# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-103: what is surely not in the scripts of a project.

``impact`` stops to warn about `rows.map(save)` when no code of the project has a
`map` of its own, and about a page that `lazy` loads when nothing else can load it. A
form that is missed here ends a warning that was right, and nobody sees it. So this
does not look for the forms that count. It knows the few that are harmless, and takes
every other place that has the word for one that counts.
"""

from __future__ import annotations

import re
from typing import Iterable, NamedTuple, Optional

TAG = "<"  # an attribute of `<button>`: the page runs what it gets

# ── places that are no code ──────────────────────────────────────────
_LINE_COMMENT = re.compile(r"^(?P<code>[^\"'`/\n]*)(?<!:)//[^\n]*", re.MULTILINE)
_BLOCK_COMMENT = re.compile(r"^[ \t]*(?:\{[ \t]*)?/\*", re.MULTILINE)
_NO_BREAK = re.compile(r"[^\n]")
_QUOTED = re.compile(r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'")
# After these a quote may be one of a page, of a pattern or of a template
_UNCLEAR = re.compile(r"[</`]|(?<!=)>")
_NAMES = re.compile(r"[\w$\s,|]*")  # `"map filter".split(" ")`

# ── words ────────────────────────────────────────────────────────────
# What code can have side by side with a name. All other words show that it is text.
_BESIDE_A_NAME = frozenset(
    "abstract accessor any as assert asserts async await boolean break case catch"
    " class const constructor continue debugger declare default defer delete do each"
    " else enum export extends false finally for from function get global if"
    " implements import in infer instanceof interface is keyof let module namespace"
    " never new null number object of out override package private protected public"
    " readonly require return satisfies set static string super switch symbol this"
    " throw true try type undefined unique unknown using var void while with"
    " yield".split()
)
_WORD_BEFORE = re.compile(r"(?<!\w)(\w+)[ \t]+\Z")
_WORD_AFTER = re.compile(r"[ \t]+(\w+)")
_GOES_ON = re.compile(r"\s*[=:(<?!\[]")
# On the same line: the one before can end in a comment, `// What it is.`
_MEMBER = re.compile(r"(?<!\.)\.[^\S\n]*\Z")
_DEFINED = re.compile(r"(?:\b(?:function|async|get|set)\s*|\*\s*)\Z")
_WITH_BODY = re.compile(  # `(fn: () => void, ms = 0): number {`
    r"\((?:[^()]|\((?:[^()]|\([^()]*\)){0,200}\)){0,1000}\)\s*(?::[^{};\n]*)?\{"
)
_NEAR = 40  # how much of the text before a word is looked at
_FAR = 1000  # the same, for a string that may be around it
# Functions of the page; the other names are those of methods
_CALLED_ALONE = frozenset(
    "setTimeout setInterval requestAnimationFrame queueMicrotask".split()
)
_BRACES = re.compile(
    r"(?P<opening>(?P<is_try>(?<![\w$.#])try\s*)?\{)|\}(?:\s*(?P<catch>catch)\s*\()?"
)

# ── what loads a file ────────────────────────────────────────────────
_LOADS = re.compile(r"(?<![\w$])(?:import|require)\s*(?:\?\.\s*)?\(")
_LOADS_MANY = re.compile(
    r"\b(?:import\s*\.\s*meta\s*\.\s*glob\w*\s*(?:<[^>()]*>)?|require\s*\.\s*context)"
    r"\s*\("
)
_QUERY = re.compile(r"(?<=.)[?#].*")  # `./page?v=1`, but `#app/page` is an alias
_DECLARED = re.compile(r"\bfunction\s+\Z")
_SPACE = re.compile(r"(?:\s|//[^\n]*|/\*(?:[^*]|\*(?!/)){0,2000}\*/)*")
_PLAIN = re.compile(r"([\"'])(?P<text>[^\"'`\\\n]*)\1|`(?P<literal>[^\"'`\\\n$]*)`")


def without_comments(text: str) -> str:
    """The text with blanks for the comments that surely are some.

    `//` counts where the line has no quote and no "/" before it, `/*` at the start of
    a line. What is left can still be a comment, a string or the text of a page.
    """
    parts: list[str] = []
    done = end = 0
    for start in _BLOCK_COMMENT.finditer(text):
        if start.start() < done:
            continue
        if end < start.end():
            end = text.find("*/", start.end())
        if end < 0:
            break
        # A template can have a line with "/*", and the comment is a later one
        if 0 <= text.find("/*", start.end(), end):
            continue
        comment = text[start.start() : end + 2]
        if comment.count("`") % 2:
            continue
        parts.append(text[done : start.start()])
        parts.append(_NO_BREAK.sub(" ", comment))
        done = end + 2
    parts.append(text[done:])
    return _LINE_COMMENT.sub(r"\g<code>", "".join(parts))


def _string_around(text: str, start: int, end: int) -> str:
    """The string that surely is around the place, or "" when there may be none."""
    line = text.rfind("\n", max(start - _FAR, 0), start) + 1
    if not line and start > _FAR:
        return ""
    for found in _QUOTED.finditer(text, line, end + _FAR):
        if _UNCLEAR.search(text, line, found.start()):
            break
        if found.end() > start:
            return found[0] if found.start() < start else ""
        line = found.end()
    return ""


class OwnMethods:
    """The methods that the project itself may define, asked for with ``in``.

    `grid.sort(save)` runs `save` when `sort` is the one of arrays. A `sort` of the
    project may keep it. `rows.sort(` defines none, and neither does `setTimeout(` for
    the function of that name. Every other place with the word may.

    Not seen: code that CBM does not search (a folder the config leaves out, a
    `.min.js` file), a `Proxy`, names listed in a template literal (`map sort`), and
    a method `catch` after a `try` with a brace in a string.
    """

    def __init__(self, texts: Optional[Iterable[str]]) -> None:
        """``texts`` is None when the project has scripts that were not searched."""
        self._texts = texts
        self._cleaned: Optional[list[str]] = None
        self._found: dict[str, bool] = {TAG: False}

    def __contains__(self, name: str) -> bool:
        if name not in self._found:
            if self._cleaned is None and self._texts is not None:
                self._cleaned = [without_comments(text) for text in self._texts]
            self._found[name] = self._cleaned is None or any(
                _may_define(name, text) for text in self._cleaned
            )
        return self._found[name]


def _may_define(name: str, text: str) -> bool:
    of_try: Optional[set[int]] = None
    for found in re.finditer(rf"(?<![\w$]){re.escape(name)}(?![\w$])", text):
        start, end = found.span()
        if _is_call(name, text, start, end) or _is_text(text, start, end):
            continue
        if name in ("catch", "finally") and _next_to(text, end) == "{":
            continue  # a method would have a "(" first
        if name == "catch":
            of_try = _catches(text) if of_try is None else of_try
            if start in of_try:
                continue
        return True
    return False


def _next_to(text: str, at: int) -> str:
    """The next character that is no space and in no comment."""
    at = _SPACE.match(text, at).end()
    return text[at : at + 1]


def _is_call(name: str, text: str, start: int, end: int) -> bool:
    before, after = text[max(start - _NEAR, 0) : start], text[end : end + 1]
    if name in _CALLED_ALONE:
        if before.rstrip().endswith("typeof"):  # `ReturnType<typeof setTimeout>`
            return True
        is_method = _WITH_BODY.match(text, end)
        return after == "(" and not (is_method or _DEFINED.search(before))
    return after in ("(", "<") and _MEMBER.search(before) is not None


def _is_text(text: str, start: int, end: int) -> bool:
    """True for a word of a sentence, or of a string that is no list of names."""
    if string := _string_around(text, start, end):
        return not _NAMES.fullmatch(string, 1, len(string) - 1)
    after = _WORD_AFTER.match(text, end)
    if after and after[1] not in _BESIDE_A_NAME:
        return True
    before = _WORD_BEFORE.search(text, max(start - _NEAR, 0), start)
    is_after_a_word = before is not None and before[1] not in _BESIDE_A_NAME
    return is_after_a_word and not _GOES_ON.match(text, end)


def _catches(text: str) -> set[int]:
    """Where `catch` belongs to a `try {`; one that is a method has none."""
    found: set[int] = set()
    open_ones: list[bool] = []
    for brace in _BRACES.finditer(text):
        if brace["opening"]:
            open_ones.append(bool(brace["is_try"]))
        elif open_ones and open_ones.pop() and brace["catch"]:
            found.add(brace.start("catch"))
    return found


class Loaded(NamedTuple):
    """What the code of a file loads by `import(...)`, `require(...)` and the like."""

    files: list[str]  # as they are written
    folders: list[str]  # patterns
    is_clear: bool  # False: some path is only known when the program runs


def loaded_in(text: str) -> Loaded:
    """What a file loads. Only one plain string says which file that is.

    Not seen: `import.defer(path)`, the function that `createRequire` gives, code in a
    string, and a path that stands in a file CBM does not read.
    """
    files: list[str] = []
    folders: list[str] = []
    cleaned = ""
    for calls, found in ((_LOADS, files), (_LOADS_MANY, folders)):
        if calls.search(text):
            cleaned = cleaned or without_comments(text)
        for call in calls.finditer(cleaned):
            start = _SPACE.match(cleaned, call.end())
            name = _PLAIN.match(cleaned, start.end() if start else call.end())
            if name and _next_to(cleaned, name.end()) in (")", ","):
                found.append(_QUERY.sub("", name["text"] or name["literal"] or ""))
            elif _DECLARED.search(cleaned, max(call.start() - _NEAR, 0), call.start()):
                continue
            elif not _string_around(cleaned, call.start(), call.end()):
                return Loaded(files, folders, False)
    return Loaded(files, folders, True)
