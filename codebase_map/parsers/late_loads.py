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
from typing import Iterable, Iterator

# These name what they take of the file, or pass on what others then take by name
_STATIC = re.compile(
    r"\bimport\b(?:[^;'\"`()*]*\bfrom)?\s*\Z"
    r"|\bexport\s+(?:type\s+)?(?:\{[^{}]*\}|\*)\s*from\s*\Z"
)
_FAR = 4000  # characters of an import that are looked at
_LONGEST = 200  # characters of a path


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
        rf"[\"'`/](?:{'|'.join(sorted(words - {''}))})(?:\.\w+)?/?"
        r"(?P<query>[?#][^\"'`\n]*)?(?P<quote>[\"'`])"
    )


def files_named(text: str, words: re.Pattern[str]) -> Iterator[str]:
    """The strings of ``text`` that ``words`` finds, but not those of static imports.

    `import * as page from "./page"` is one of them: it has the whole file.
    """
    for match in words.finditer(text):
        end = match.start("quote")
        line = text.rfind("\n", 0, end) + 1
        start = text.rfind(match["quote"], max(line, end - _LONGEST), end)
        if start < 0 or _STATIC.search(text[max(start - _FAR, 0) : start]):
            continue
        yield text[start + 1 : end - len(match["query"] or "")]
