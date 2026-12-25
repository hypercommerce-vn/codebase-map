# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-103: who else loads a file that `lazy(() => import("./page"))` loads.

`import("./page")` says nothing about which functions of the file are used. With
`lazy` around it, it does: the default export. This answers for the whole file only
when nothing else loads it, in whatever way. So the other places are not told apart:
each string that names the file is one, apart from `import { load } from "./page"`.
"""

from __future__ import annotations

import posixpath
import re
from typing import Iterable, Iterator, NamedTuple

from codebase_map.parsers.typescript_parser import _CodeLines

_STATIC = re.compile(r"\b(?:from|import)\s*\Z")
_CALLED = re.compile(r"\b(?:import|require)\s*\(\s*(?:/\*[^*]*\*/\s*)*\Z")
_BEFORE = 200  # characters that are looked at before a string
# `import(path)`, `require("./" + name)`; `require(["a"], ...)` names its files
_COMPUTED = re.compile(
    r"(?<![\w$.])(?<!function )(?:import|require)\s*\(\s*"
    r"(?:[\w$(]|(?P<quote>[\"'])[^\"'\n]*(?P=quote)\s*\+)"
)
_COMPUTED_TEMPLATE = re.compile(r"\b(?:import|require)\(\s*`\$\{")


class NamedFile(NamedTuple):
    source: str  # as it is written
    is_loaded: bool  # it stands in `import(...)` or `require(...)`


def words_for(paths: Iterable[str]) -> re.Pattern[str]:
    """What finds each string that may name one of these files."""
    words: set[str] = set()
    for path in paths:
        folder, _, name = path.rpartition("/")
        words.add(re.escape(name.partition(".")[0]))
        words.add(re.escape(posixpath.splitext(name)[0]))
        if name.startswith("index."):  # `import("./pages")`, `import("..")`
            words.update((re.escape(posixpath.basename(folder)), r"\.\.?"))
    return re.compile(
        rf"[\"'`/](?:{'|'.join(sorted(words - {''}))})(?:\.\w+)?/?(?P<quote>[\"'`])"
    )


def files_named(text: str, words: re.Pattern[str]) -> Iterator[NamedFile]:
    """The strings of ``text`` that ``words`` finds, but not static imports."""
    for match in words.finditer(text):
        end = match.start("quote")
        line = text.rfind("\n", 0, end) + 1
        start = text.rfind(match["quote"], max(line, end - _BEFORE), end)
        if start < 0:
            continue
        before = text[max(start - _BEFORE, 0) : start]
        if not _STATIC.search(before):
            loaded = _CALLED.search(before) is not None
            yield NamedFile(text[start + 1 : end], loaded)


def loads_any_file(text: str) -> bool:
    """True for `import(path)`: only the running program knows which file that is."""
    if _COMPUTED_TEMPLATE.search(text):
        return True
    if not _COMPUTED.search(text):
        return False
    lines = text.split("\n")  # it may be in a comment
    code = "\n".join(line for line, _ in _CodeLines.clean_all(lines))
    return _COMPUTED.search(code) is not None
