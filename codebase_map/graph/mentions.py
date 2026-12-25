# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-102: what the graph does not know, so ``impact`` can say so.

A call graph is silent about two things: code CBM cannot read, and uses of a
function that are not calls it could link (``onClick={save}``, a route table, a
name in an HTML page). Reading silence as "nothing uses this" is how a tool
tells someone an edit is safe when it is not. This module finds both:

* ``find_unread`` lists the project's code files that gave no functions;
* ``find_mentions`` lists where a function is named and no edge explains it.

The search is textual on purpose. It has to work in languages CBM has no parser
for, and it only has to be good enough to answer "do we know?" When a line is
in doubt it counts as a mention: the price is an extra "unknown", not a wrong
"nothing uses this".
"""

from __future__ import annotations

import hashlib
import os
import re
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Iterator, Optional, Union

from codebase_map.config import DEFAULT_EXCLUDE_DIRS, Config
from codebase_map.fingerprint import HASH_LENGTH
from codebase_map.graph.models import EdgeType, Graph, Node, NodeType
from codebase_map.graph.script_bindings import Bindings
from codebase_map.parsers.base import decode_source
from codebase_map.parsers.html_parser import HTML_EXTENSIONS, is_map_content, split_page
from codebase_map.parsers.script_text import INNER, ScriptText, read_templates

MAX_PLACES = 5  # places kept per name; the total is always kept

# Why a file is in ``unread``
UNSUPPORTED = "unsupported"  # no parser for this kind of file
NOT_IN_SOURCES = "not_in_sources"  # readable, but the config does not include it
SYNTAX_ERROR = "syntax_error"  # the parser gave up on it
UNREADABLE = "unreadable"  # cannot be opened or decoded
TOO_LARGE = "too_large"  # listed, but not searched for names

_PYTHON = (".py",)
_MODULES = (".py", ".pyi", ".pyx")  # what `import` may find
_SCRIPT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
_MARKUP = HTML_EXTENSIONS + (".vue", ".svelte", ".astro", ".mdx", ".ejs", ".hbs")
_MARKUP += (".jinja", ".j2", ".twig", ".erb", ".cshtml", ".razor", ".handlebars")
_MARKUP += (".njk", ".pug", ".phtml")
_C_LIKE = (".dart", ".swift", ".php", ".rs", ".java", ".kt", ".kts", ".go", ".cs")
_C_LIKE += (".c", ".cc", ".cpp", ".h", ".hpp", ".m", ".mm", ".scala", ".groovy")
_OTHER = (".rb", ".ex", ".exs", ".lua", ".r", ".jl", ".pl", ".sql", ".ipynb", ".gs")
_CODE = _PYTHON + _SCRIPT + _MARKUP + _C_LIKE + _OTHER
# HC-AI | ticket: FDD-TOOL-CODEMAP
# Files that hold no JavaScript; ".gs" is Google Apps Script
NO_SCRIPTS = tuple({*_PYTHON, *_C_LIKE, *_OTHER} - {".php", ".gs", ".ipynb"})

# Dependencies and build output that only other languages have
_SKIP_DIRS = set(DEFAULT_EXCLUDE_DIRS) | {
    "vendor",
    "Pods",
    "target",
    "bower_components",
    "htmlcov",
}
_SKIP_FILES = (".min.js", ".bundle.js", ".d.ts")
_MAX_BYTES = 2_000_000

# Constructors are reached through their class, never by their own name
_CONSTRUCTORS = ("__init__", "constructor")


@dataclass
class SourceText:
    """The text of one file, as ``find_mentions`` needs it."""

    path: str
    text: str  # lines joined with "\n", so line numbers match the graph's
    parsed: bool = True  # False when the graph has no functions of this file
    # {name used in this file: the function it stands for}, where they differ:
    # `import Form from "./customer-form"` names the function CustomerForm
    aliases: dict[str, str] = field(default_factory=dict)
    # Python import targets that are not project code: "json", "os.path.join"
    external: set[str] = field(default_factory=set)
    # {name used in this file: the project file it stands for as a whole}:
    # `import tasks`, `import * as api from "./api"`, `const api = require("./api")`
    modules: dict[str, str] = field(default_factory=dict)
    # names of calls on an object, in top-level code, that have no edge
    missed: set[str] = field(default_factory=set)
    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # STACK-103: (line, column, word) of each name with an edge of its own; the
    # (function name, line) from where a function goes on to an unknown place, also
    # under another name; and the names of the functions that top-level code hands
    # on, for such an edge explains no other place
    linked: set[tuple[int, int, str]] = field(default_factory=set)
    open: set[tuple[str, int]] = field(default_factory=set)
    handed: set[str] = field(default_factory=set)
    page: bool = False  # part of an HTML page CBM read
    # {function: a second one that its name stands for in this file}: the default
    # export of `const Table = memo(Rows); export default Table` is imported as `Rows`
    also: dict[str, str] = field(default_factory=dict)


# ─────────────────────────────────────────────────────────────────────
# Files CBM does not read
# ─────────────────────────────────────────────────────────────────────
def find_unread(
    config: Config, read: dict[str, dict[str, Any]], failures: dict[str, str]
) -> tuple[dict[str, dict[str, str]], list[SourceText], set[str]]:
    """Return ``({path: {reason, hash}}, texts, words)`` for code CBM did not read.

    ``read`` holds the files the parsers were given, ``failures`` those they
    could not parse. ``exclude`` and ``exclude_dirs`` of the config apply, and so do
    the usual dependency and build folders, hidden folders and CBM's own output
    folder. A file that is too large keeps its entry but has no text. ``words`` are
    those that names of Python modules in the project have, also of excluded ones.
    """
    unread = {
        path: {"reason": reason, "hash": read[path]["hash"]}
        for path, reason in failures.items()
    }
    texts: list[SourceText] = []
    closed: list[str] = []  # folders that may not be listed
    words: set[str] = set()
    for path, full in _code_files(config, closed, words):
        if path in read:
            continue
        if path.endswith(_PYTHON + _SCRIPT + HTML_EXTENSIONS):
            reason = NOT_IN_SOURCES
        else:
            reason = UNSUPPORTED
        try:
            with open(full, "rb") as handle:
                size = os.fstat(handle.fileno()).st_size
                raw = handle.read(_MAX_BYTES + 1)
        except OSError:
            unread[path] = {"reason": UNREADABLE, "hash": ""}
            continue
        if path.endswith(HTML_EXTENSIONS) and is_map_content(raw):
            continue  # a map CBM exported names every function and uses none
        if size > _MAX_BYTES:
            # the size stands in for the part that was not read
            digest = hashlib.sha256(raw + str(size).encode()).hexdigest()
            unread[path] = {"reason": TOO_LARGE, "hash": digest[:HASH_LENGTH]}
            continue
        digest = hashlib.sha256(raw).hexdigest()
        unread[path] = {"reason": reason, "hash": digest[:HASH_LENGTH]}
        try:
            text = decode_source(raw)
        except UnicodeDecodeError:
            text = raw.decode("utf-8", errors="replace")
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        texts.append(SourceText(path, text, parsed=False))
    for path in closed:
        unread[path] = {"reason": UNREADABLE, "hash": ""}
    return dict(sorted(unread.items())), texts, words


def _code_files(
    config: Config, closed: list[str], words: set[str]
) -> Iterator[tuple[str, str]]:
    """Every code file under the project root that the config does not exclude.

    Folders that cannot be opened are added to ``closed``, and the words of module
    names to ``words``. Excluded folders are entered for these alone, but not the
    folders of dependencies and build output.
    """
    root = str(config.project_root)
    scopes = [
        (Path(os.path.normpath(s.path)).as_posix(), s.exclude, set(s.exclude_dirs))
        for s in config.sources
    ]
    output = Path(os.path.normpath(config.output.dir)).as_posix()

    def excluded(path: str, name: str) -> bool:
        """True when a source covering ``path`` excludes it.

        A path that no source covers is held against the rules of all of them:
        a config that leaves out ``tests`` does so for the whole project.
        """
        inside = [
            (path if base == "." else path[len(base) + 1 :], exclude, dirs)
            for base, exclude, dirs in scopes
            if base == "." or path.startswith(base + "/")
        ]
        rules = inside or [(path, exclude, dirs) for _, exclude, dirs in scopes]
        return any(
            name in dirs or any(part in rel for part in exclude)
            for rel, exclude, dirs in rules
        )

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # STACK-103: an excluded `common/events.py` is not a package from elsewhere
    left_out: set[str] = set()  # excluded folders

    def note(error: OSError) -> None:
        folder = os.path.relpath(error.filename, root).replace(os.sep, "/")
        words.update(folder.split("/"))
        if folder not in left_out:
            closed.append(f"{folder}/")

    if os.path.exists(os.path.join(root, "__init__.py")):
        words.add(os.path.basename(os.path.abspath(root)))
    for dirpath, dirnames, filenames in os.walk(root, onerror=note):
        folder = os.path.relpath(dirpath, root).replace(os.sep, "/")
        prefix = "" if folder == "." else f"{folder}/"
        inside: list[str] = []
        for name in sorted(dirnames):
            if name.startswith("."):
                continue
            if name in _SKIP_DIRS or prefix + name == output:
                words.add(name)
                continue
            if os.path.islink(os.path.join(dirpath, name)):
                words.add(name)  # `os.walk` does not enter it
            inside.append(name)
            if folder in left_out or excluded(prefix + name, name):
                left_out.add(prefix + name)
        dirnames[:] = inside
        for name in filenames:
            if name.endswith(_MODULES):
                words.update((prefix + name[: name.rindex(".")]).split("/"))
            if folder in left_out:
                continue
            if not name.endswith(_CODE) or name.endswith(_SKIP_FILES):
                continue
            if not excluded(prefix + name, ""):
                yield prefix + name, os.path.join(dirpath, name)


# ─────────────────────────────────────────────────────────────────────
# Files whose functions may be used from outside
# ─────────────────────────────────────────────────────────────────────
def open_files(
    files: dict[str, dict[str, Any]], importers: dict[str, list[tuple[str, str]]]
) -> dict[str, str]:
    """``{path: reason}`` for files whose exports CBM cannot follow to a user.

    ``importers`` maps a file to ``(importing file, how)``; ``how`` is "names",
    "star" for ``export * from`` (which only passes the exports on), or "whole"
    for ``import("./x")`` (which loads the file without naming a function).

    A test does not count as a user: that it imports one handler of a route file
    says nothing about who calls the others.
    """

    def is_open(path: str, seen: frozenset[str]) -> bool:
        users = [
            (user, how)
            for user, how in importers.get(path, [])
            if is_test(path) or not is_test(user)
        ]
        return all(
            how == "star" and (user in seen or is_open(user, seen | {user}))
            for user, how in users
        )

    result: dict[str, str] = {}
    for path in files:
        if any(how == "whole" for _, how in importers.get(path, [])):
            result[path] = "loaded_whole"
        elif is_open(path, frozenset({path})):
            result[path] = "not_imported"
    return result


_TEST_PATH = re.compile(
    r"(?:^|/)(?:tests?|__tests__|e2e|cypress|spec)/"
    r"|(?:^|/)(?:test_[^/]*|[^/]*_test|conftest)\.py$"
    r"|\.(?:test|spec|stories|cy)\.\w+$"
)


# HC-AI | ticket: FDD-TOOL-CODEMAP
def is_beside(node: Node, line: int) -> bool:
    """True when ``line`` has the function and, next to it, its name again.

    In `const App = { a() {}, b() { run(App.a); } }` a place on this line is not
    inside the function `a`, although the line is.
    """
    return "named_beside" in node.metadata and line in (node.line_start, node.line_end)


# HC-AI | ticket: FDD-TOOL-CODEMAP
def _innermost(around: list[Node]) -> list[Node]:
    """The functions and classes of a line that have no other one of it inside.

    An edge accounts for a place because the function it starts from is reported.
    One from `hook` does not report the `run` inside it, nor does one from a class
    report its methods. Two that share the line, such as `{ a() {}, b() {} }`, are
    both returned: which of them has the place is not known.
    """
    if len(around) < 2:
        return list(around)
    outer = {node.metadata.get("nested_in") or node.parent_class for node in around}
    outer |= {node.metadata.get("wrapped_in") for node in around}

    # line -> where the first one ends that starts there, or after it
    ends: dict[int, int] = {}
    for node in around:
        ends[node.line_start] = min(
            node.line_end, ends.get(node.line_start, node.line_end)
        )
    later: dict[int, int] = {}
    first = max(node.line_end for node in around)
    for start in sorted(ends, reverse=True):
        later[start] = first
        first = min(first, ends[start])
    return [
        node
        for node in around
        if node.id not in outer and node.line_end <= later[node.line_start]
    ]


def is_test(path: str) -> bool:
    return bool(_TEST_PATH.search(path))


# ─────────────────────────────────────────────────────────────────────
# Names without an edge
# ─────────────────────────────────────────────────────────────────────
_NAMES = re.compile(r"[^\W\d][\w$]*|\$[\w$]+")
# The same words and the line breaks. The ASCII form is faster and is enough
# when every name searched for is ASCII.
_WORDS = re.compile(r"\n|[^\W\d][\w$]*|\$[\w$]+")
_ASCII_WORDS = re.compile(r"[\n]|[a-zA-Z_$][a-zA-Z0-9_$]*", re.ASCII)
_LINE_BREAK = re.compile("\n")
_RUN = re.compile(r"[\w$]+")
_FEW_WORDS = 8  # on a line that are looked for one by one
_QUOTED = r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'"
_TRIPLE = (
    r"\"\"\"[^\"\\]*(?:(?:\\.|\"(?!\"\"))[^\"\\]*)*\"\"\""
    r"|'''[^'\\]*(?:(?:\\.|'(?!''))[^'\\]*)*'''"
)
# "//" after a colon, a quote or a word is part of a URL, and "/*" in "image/*"
# opens nothing: taking either for a comment would hide the code behind it
_BLOCK_COMMENT = r"(?<![\"'\w*\\])/\*.*?\*/"
_COMMENT = rf"(?<![:\"'\w/\\])//[^\n]*|{_BLOCK_COMMENT}"
# A regular expression where a value is expected. A quote inside does not open a
# string; its words are left in, for this may be text in JSX that looks like one.
_VALUE_AHEAD = r"(?:(?<=[(=,:\[!&|?;{])|(?<=[(=,:\[!&|?;{>] )|(?<=return ))"
_REGEX = r"/(?![/*])(?:[^/\\\[\n]|\\.|\[(?:[^\]\\\n]|\\.)*\])+/"

# Everything in a file that is not plain code: comments (no group), imports,
# exports and strings. Each pattern starts with a look-ahead for the characters
# a match can begin with, which is what keeps the search fast. A statement is
# found by the line break before it.
_PYTHON_TOKENS = re.compile(
    r"(?=[\#\"'\n])(?:\#[^\n]*"
    # a string that starts its line is a docstring, or text either way
    rf"|\n[ \t]*[rRuUbB]{{0,2}}(?:{_TRIPLE})"
    r"|(?P<import>\n[ \t]*(?:from[ \t]+[\w.]+[ \t]+import\b[ \t]*(?:\([^)]*\)|[^\n]*)"
    r"|import[ \t][^\n]*))"
    rf"|(?P<string>{_TRIPLE}|{_QUOTED}))",
    re.DOTALL,
)
_SCRIPT_TOKENS = re.compile(
    rf"(?=[/\"'`\n])(?:{_COMMENT}|(?P<regex>{_VALUE_AHEAD}{_REGEX})"
    r"|(?P<import>\n[ \t]*import\b[^;'\"()]*['\"][^'\"\n]*['\"]"
    r"|\n[ \t]*(?:const|let|var)\s+(?:\{[^{}]*\}|[\w$]+)\s*=\s*"
    r"require\(\s*['\"][^'\"\n]*['\"]\s*\))"
    r"|(?P<reexport>\n[ \t]*export\s*\{[^{}]*\}\s*from\b)"
    r"|(?P<export>\n[ \t]*(?:export\s*\{[^{}]*\}"
    r"|module\.exports\s*=\s*(?:\{[^{}()]*\}|[\w$]+[ \t]*;?[ \t]*$)"
    r"|(?:module\.)?exports\.(?P<cjs>[\w$]+)\s*=\s*(?P=cjs)[ \t]*;?[ \t]*$"
    r"|export\s+default\s+(?:[\w$]+[ \t]*;?[ \t]*$|[\w$.]+\s*\(\s*[\w$]+\s*[,)])))"
    rf"|(?P<string>{_QUOTED}|`(?:[^`\\]|\\.)*`))",
    re.DOTALL | re.MULTILINE,
)
# In a page "//" is mostly text or a URL: it is a comment when it starts its line
_MARKUP_TOKENS = re.compile(
    rf"(?=[</\n])(?:<!--.*?-->|\n[ \t]*//[^\n]*|{_BLOCK_COMMENT})", re.DOTALL
)
_OTHER_TOKENS = re.compile(
    rf"(?=[</\#])(?:<!--.*?-->|{_COMMENT}"
    # "#" comments of Ruby, PHP and Elixir; "#[" and "#{" are code there
    r"|(?<!\S)\#(?![\[{\w])[^\n]*)",
    re.DOTALL,
)

# `a as b` in an import or export list, `a: b` in a require or an exports object
_RENAMED = re.compile(
    r"([\w$]+)(?:(?:\s|/\*(?:(?!\*/).)*\*/)+as\s+|\s*:\s*)([\w$]+)", re.DOTALL
)
# HC-AI | ticket: FDD-TOOL-CODEMAP
# What an export statement gives a name by itself: `{ a, b: b }` and `= a`, but not
# `{ all: [a] }`, `{ b: x.a }` or `{ b: a || c }`, where `a` is used
_NOT_CODE = re.compile(rf"{_COMMENT}|{_QUOTED}", re.DOTALL)
_BRACKETS = re.compile(r"\[[^\[\]]*\]")
_LISTED = re.compile(r"(?<=[{,])\s*(?:([\w$]+)\s*:\s*)?([\w$]+)(?=\s*[,}])")
_ALONE = re.compile(r"(?<=[\s=(])([\w$]+)(?=\s*(?:[;,)]|$))")
_AFTER_AS = re.compile(r"\bas\s+$")
# What follows a name that is being given a value or is an arrow's parameter
_ASSIGNED = re.compile(r"\s*=(?!=)")
# ... unless it is the type of what is assigned: `config: Config = None`
_TYPE_OF = re.compile(r"[:|&]\s*[\w.]*$")
_KEY = re.compile(r"\??:")
# The object a member is read from: `json` in `json.decoder.` before a name
_OWNER = re.compile(r"(?<![\w.)\]])([^\W\d]\w*(?:\.\w+)*)\.$")
# What makes a name a call or an element; `<Name` is seen from what is before it.
# The parser links no call whose "(" is on the next line.
_CALLED = re.compile(
    r"[^\S\n]*(?:<[^<>()=;\n]*(?:<[^<>()=;\n]*>[^<>()=;\n]*)*>[^\S\n]*)?(?:\?\.)?\("
)
# HC-AI | ticket: FDD-TOOL-CODEMAP
_READ = re.compile(r"(?:\.\s*|\[[\"'`])(?P<name>[\w$]+)")  # `o.save`, `o["save"]`
_MEMBER = re.compile(r"\s*(?:\?\.(?!\[)|\.(?!__dict__))")
_DICT_KEY = re.compile(r"\s*:")
# HC-AI | ticket: FDD-TOOL-CODEMAP
_PART = re.compile(r"(?<![\w.)\]])<[A-Z][\w$]*\.")  # `<Card.Row />` has no edge
# A component in JSX that the parser links; not `Map<Row>` or `<Row.Cell />`
_ELEMENT = re.compile(r"(?<![\w.)\]])<(?=[A-Z][\w$]*(?:[\s/>]|$))")
_MAX_IN_BRACES = 200  # how far back the "{" of f"{...}" is looked for
_UNQUOTED = re.compile(r"[^{}\"'`]*")
# What stands before a value in the code of a string: `return api.save;`,
# `f = api.save`, `run(api.save)`. A name alone may be prose: "Please return save".
_MEMBER_VALUE = re.compile(
    r"(?:\b(?:return|await|new|throw|typeof|void|yield)\s+|(?<![=!<>])=\s*"
    r"|(?:\|\||&&|=>|\?\??|\[|\?[^?:\n]*:)\s*|!|[\w$]\((?:[^()\n]*,)?\s*)"
    r"(?:[\w$]+\??\.)+$"
)
_VALUE = re.compile(
    r"(?:(?:^|[;{}()>:\n]|\belse)\s*return\s+|\s=\s+|(?:\|\||&&|\?\?)\s*"
    r"|(?:\)|(?:^|[(,=])\s*[\w$]+)\s*=>\s*|[\w$]\((?:[^()\n]*,)?\s*"
    r"|\bfrom\s+[\w.]+\s+import\s+(?:\w+\s*,\s*)*)$"
)
_VALUE_ENDS = re.compile(r"\s*(?:[;,()\]}\"'`?:\n]|\|\||&&|$)|\.\w")
_CALL_IN_STRING = re.compile(r"(?:\?\.|\.(?:bind|call|apply))?\(| \(\)")
# ... but not in a query or a URL: `ON a.count = b.count`, `?sort=user.name`
_QUERY = re.compile(
    r"(?:\s|\(|--[^\n]*\n)*(?:FROM\s|(?i:(?:explain\s+(?:analyze\s+)?)?(?:select\s"
    r"|(?:insert|replace|merge)\s+into\s|update\s+[\w.\"`]+\s+set\s|delete\s+from\s"
    r"|with\s+(?:recursive\s+)?\w+\s*(?:\([^()]*\)\s*)?as\s|alter\s+table\s"
    r"|create\s+(?:table|view|index)\s|(?:(?:left|right|inner|full|cross)\s+)?"
    r"(?:outer\s+)?join\s|(?:where|and|or|having|(?:order|group)\s+by)\s(?!=)"
    r"|(?:on|set)\s+[\w.\"`]+\s*=)))"
)
_IN_QUERY = re.compile(
    r"(?<![\w.])(?:count|sum|avg|min|max|lower|upper|coalesce|length|date)\s*\([^()]*$",
    re.IGNORECASE,
)
_IN_URL = re.compile(r"://[^\s'\"]*$")
# What stands around a string that is part of an expression, not a docstring; a
# "..." after it is the body of a function that has none
_OPENS_VALUE = tuple("([{,=+%\\")
_VALUE_GOES_ON = re.compile(r"[,)\]}+%]|\.[^\W\d]")
_QUOTE = re.compile("[\"']")
_F_STRING = re.compile(r"(?<!\w)(?:[fF][rR]?|[rR][fF])$")  # what is before the quote
_DECLARES = re.compile(
    r"\b(?:def|class|function\s*\*?|const|let|var)\s+$"
    r"|(?<![\w$.])(?:get|set)\s+$"  # `{ get total() {...}, set total(v) {...} }`
)
# `__all__ = ["save"]` names the functions of the file itself
_ALL = re.compile(r"\n__all__\s*(?:\+?=|\.extend\()\s*[\[(][^\])]*$")
_MAX_ALL = 4000


def find_mentions(
    graph: Graph, texts: list[SourceText], settled: set[tuple[str, str]]
) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """Return the names used without an edge, and the files used as a value.

    The first is ``{function name: {"total": n, "at": ["path:line", ...]}}``. The
    second holds the files that some code passes on or reads as one object, as in
    ``Object.values(handlers)`` or ``inspect.getmembers(tasks)``: any function in
    them may be called.

    A place counts when it names the function and nothing in the graph accounts
    for it: not the definition, an import or a comment, and not a line inside a
    function that has an edge to a function of that name. Places are per name,
    not per function, because a name is all an unlinked place gives. ``settled``
    has (node id, name) where an edge accounts for each call of that name.
    """
    index = _GraphIndex(graph, settled)
    # Code CBM read says the most, then other code, then words in a string
    found: dict[str, set[tuple[int, str, int]]] = {}
    values: set[str] = set()
    for source in texts:
        in_file = _FileIndex(index, source)
        for name, line in source.open:
            found.setdefault(name, set()).add((0, source.path, line))
        for part in _parts(source):
            for name, line, weak, loose in _names_in(part, index, in_file, values):
                rank = 2 if weak else int(not source.parsed)
                second = source.also.get(name)
                if second and (loose or not in_file.explains(second, line)):
                    found.setdefault(second, set()).add((rank, source.path, line))
                if not loose and in_file.explains(name, line):
                    continue
                found.setdefault(name, set()).add((rank, source.path, line))
    result: dict[str, dict[str, Any]] = {}
    for name in sorted(found):
        best: dict[tuple[str, int], int] = {}  # one entry per line
        for rank, path, line in found[name]:
            best[path, line] = min(rank, best.get((path, line), rank))
        places = sorted((rank, path, line) for (path, line), rank in best.items())
        result[name] = {
            "total": len(places),
            "at": [f"{path}:{line}" for _, path, line in places[:MAX_PLACES]],
        }
    return result, values


# HC-AI | ticket: FDD-TOOL-CODEMAP
# What a server fills in, also inside a script, and the line breaks
_TEMPLATE = re.compile(r"\n|\{\{[^{}]*\}\}|\{%[^%]*%\}|<%[^%]*%>")


def _parts(source: SourceText) -> list[SourceText]:
    """The scripts of a page CBM read, each as a script, and then its markup.

    `{{ total(cart) }}` in a script is no JavaScript: it is looked at as markup
    too. Any other file is one part.
    """
    if not (source.parsed and source.path.endswith(HTML_EXTENSIONS)):
        return [source]
    scripts, markup = split_page(source.text)
    path = f"{source.path}.js"
    parts = [replace(source, path=path, text=text, page=True) for text in scripts]
    templates = "".join(_TEMPLATE.findall(source.text))
    for text in (markup, templates):
        parts.append(replace(source, text=text, page=True))
    return parts


class _GraphIndex:
    """The parts of the graph that explain why a name is written somewhere."""

    def __init__(self, graph: Graph, settled: set[tuple[str, str]]) -> None:
        self.nodes_in: dict[str, list[Node]] = {}
        count: dict[str, int] = {}
        for node in graph.nodes.values():
            self.nodes_in.setdefault(_posix(node.file_path), []).append(node)
            count[node.name] = count.get(node.name, 0) + 1
        self.names = {name for name in count if name not in _CONSTRUCTORS}
        self.wanted = self.names | {"\n"}
        # `cart.total = 5` runs the setter of `total`
        self.setters = {
            node.name
            for node in graph.nodes.values()
            if any(item.endswith(".setter") for item in node.decorators)
            or "setter" in node.metadata
        }
        plain = all(name.isascii() for name in self.names)
        self.words = _ASCII_WORDS if plain else _WORDS
        self.shared = {name for name, total in count.items() if total > 1}

        self.used: dict[str, set[str]] = {}  # node id -> names it has an edge to
        self.recursive: set[str] = set()  # ids of nodes with an edge to themselves
        # node id -> names of calls on an object that no edge could be made for
        self.missed: dict[str, set[str]] = {}
        # Python file -> (name, name it has in the file) of what it imports
        self.imported: dict[str, set[tuple[str, str]]] = {}
        bare: dict[str, set[str]] = {}  # node id -> names called, not linked
        for edge in graph.edges:
            target = graph.nodes.get(edge.target)
            if edge.edge_type is EdgeType.IMPORTS:
                path = edge.metadata.get("file", "")
                if target:
                    pair = target.name, edge.metadata.get("as", target.name)
                    self.imported.setdefault(path, set()).add(pair)
            elif target is None:
                owner, _, name = edge.target.rpartition(".")
                if owner and name in self.names:
                    self.missed.setdefault(edge.source, set()).add(name)
                elif name in self.names and (edge.source, name) not in settled:
                    bare.setdefault(edge.source, set()).add(name)
            elif edge.source == edge.target:
                self.recursive.add(edge.source)
            elif edge.metadata.get("via") != "value":
                self.used.setdefault(edge.source, set()).add(target.name)
        # `App.save(); save()`: the edge to App.save says nothing about the other
        for source, names in bare.items():
            both = names & self.used.get(source, set())
            if both:
                self.missed.setdefault(source, set()).update(both)
        self.module_calls = {
            path: {
                graph.nodes[i].name
                for i in {*info.get("calls", ())} - {*info.get("handed", ())}
            }
            for path, info in (graph.metadata.get("files") or {}).items()
        }


class _FileIndex:
    """Which function each line of one file belongs to."""

    def __init__(self, index: _GraphIndex, source: SourceText) -> None:
        self._index = index
        self.nodes = sorted(
            index.nodes_in.get(source.path, []) if source.parsed else [],
            key=lambda node: node.line_start,
        )
        self.names = {node.name for node in self.nodes if not node.parent_class}
        self._methods = {node.name for node in self.nodes if node.parent_class}
        self.definitions = {(node.name, node.line_start) for node in self.nodes}
        self._starts = [node.line_start for node in self.nodes]
        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # For each function the last one before it that ends later, or -1. None in
        # between reaches a line that it does not reach, so ``_around`` skips them:
        # looking at all takes time that grows with the square of the file.
        self._ends_later: list[int] = []
        for position, node in enumerate(self.nodes):
            earlier = position - 1
            while earlier >= 0 and self.nodes[earlier].line_end <= node.line_end:
                earlier = self._ends_later[earlier]
            self._ends_later.append(earlier)
        self._module_calls = index.module_calls.get(source.path, set())
        self._module_calls = self._module_calls - source.handed
        self._module_missed = source.missed
        self.imported = index.imported.get(source.path, set())
        self._lines = source.text.split("\n") if self.nodes else []
        # What was found out before. A minified file has all its names on one line.
        self._explained: dict[tuple[str, int], bool] = {}
        self._on_line: dict[int, tuple[list[Node], list[Node]]] = {}
        self._reads: dict[int, set[str]] = {}
        self._calls_itself: dict[str, bool] = {}

    def _around(self, line: int) -> list[Node]:
        position = bisect_right(self._starts, line) - 1
        found: list[Node] = []
        while position >= 0:
            if line <= self.nodes[position].line_end:
                found.append(self.nodes[position])
                position -= 1
            else:
                position = self._ends_later[position]
        return found[::-1]

    def in_scope(self, name: str, line: int) -> bool:
        """True when a bare ``name`` can mean a function of this Python file.

        A method is only in scope in the body of its class, not in functions.
        """
        if name in self.names or name not in self._methods:
            return name in self.names
        classes = (NodeType.CLASS, NodeType.MODEL)
        return all(node.node_type in classes for node in self._around(line))

    def explains(self, name: str, line: int) -> bool:
        """True when an edge accounts for ``name`` on this line."""
        if not self.nodes:
            return name in self._module_calls and name not in self._module_missed
        if (name, line) not in self._explained:
            self._explained[name, line] = self._find_edge(name, line)
        return self._explained[name, line]

    def _find_edge(self, name: str, line: int) -> bool:
        if line not in self._on_line:
            around = self._around(line)
            self._on_line[line] = around, _innermost(around)
        around, inner = self._on_line[line]
        after = bisect_right(self._starts, line)
        index = self._index
        if after < len(self.nodes) and self._lines[line - 1].lstrip().startswith("@"):
            # a decorator of the next function
            around = [*around, self.nodes[after]]
            if name in index.used.get(self.nodes[after].id, ()):
                inner = around[-1:]
        if any(name in index.missed.get(node.id, ()) for node in around):
            return False
        if inner and all(name in index.used.get(node.id, ()) for node in inner):
            return not self._may_be_beside(name, line, inner)
        if len(inner) == 1 and self._is_recursion(name, inner[0], around):
            return True
        # Inside the function itself: recursion, unless another function has the
        # same name — `login() { return api.login() }` is about the other one.
        if name not in index.shared and any(
            node.name == name and not is_beside(node, line) for node in around
        ):
            return True
        if around or name in self._module_missed:
            return False
        return name in self._module_calls

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # `const walk = () => { walk(); }` in a function that calls it: the inner one
    # calls itself, which is no use from elsewhere. A `walk` that it gets in another
    # way, `const { walk } = tree`, may be any function.
    def _is_recursion(self, name: str, node: Node, around: list[Node]) -> bool:
        used = self._index.used
        if node.name != name or node.id not in self._index.recursive:
            return False
        if not any(name in used.get(outer.id, ()) for outer in around):
            return False
        if node.id in self._calls_itself:
            return self._calls_itself[node.id]
        word = re.escape(name)
        other = rf"(?:[{{\[,(:]|\b(?:const|let|var)\b)\s*{word}(?![\w$])(?!\s*\()"
        code = "\n".join(self._lines[node.line_start - 1 : node.line_end])
        declared = re.search(rf"(?<![\w$]){word}(?![\w$])", code)
        is_same = not declared or not re.search(other, code[declared.end() :])
        self._calls_itself[node.id] = is_same
        return is_same

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # Two kinds of code are in no node of their own, and an edge of the node next to
    # them says nothing about them: a getter, `get go() { return this.o.save; }` in a
    # class, and what shares its line with a function, as `b` does in
    # `{ a: () => api.save(), b: o.save }`.
    def _may_be_beside(self, name: str, line: int, inner: list[Node]) -> bool:
        """True when ``name`` may stand in such a place of a script."""
        node = inner[0]
        if (
            node.metadata.get("language") != "typescript"
            or "nested_in" in node.metadata
        ):
            return False  # an outer function is reported with the one inside it
        # `@Controller` makes a class a route
        kinds = (NodeType.CLASS, NodeType.ROUTE)
        if not node.parent_class and node.node_type in kinds:
            if line == node.line_start:
                return False
        elif line not in (node.line_start, node.line_end):
            return False
        elif name in self._module_missed:
            return True
        if line not in self._reads:
            self._reads[line] = {
                found["name"]
                for found in _READ.finditer(self._lines[line - 1])
                if not _CALLED.match(found.string, found.end())
            }
        return name in self._reads[line]

    def is_header(self, line: int) -> bool:
        """True on a line that declares or decorates: `class A(Base):`."""
        text = self._lines[line - 1] if self.nodes else ""
        return any(node.line_start == line for node in self.nodes) or (
            text.lstrip().startswith("@")
        )

    def rebinds(self, name: str, line: int) -> bool:
        """True when a function around this line has its own variable ``name``."""
        own = re.compile(
            rf"\b(?:for|as|const|let|var)\s+(?:\{{[^{{}}]*)?{re.escape(name)}(?![\w$])"
            rf"|^[ \t]*{re.escape(name)}\s*=(?![=>])",
            re.MULTILINE,
        )
        word = re.compile(rf"(?<![\w$.]){re.escape(name)}(?![\w$])")
        for node in self._around(line):
            if "wrapped" in node.metadata:
                continue  # it starts with the arguments of the wrapper
            body = "\n".join(self._lines[node.line_start - 1 : node.line_end])
            parameters = re.split(
                r"\)\s*(?:->[^:]*)?:|=>|\)[^(){]*\{", body, maxsplit=1
            )
            if word.search(parameters[0]) or own.search(body):
                return True
        return False


def _names_in(
    source: SourceText, index: _GraphIndex, in_file: _FileIndex, values: set[str]
) -> Iterator[tuple[str, int, bool, bool]]:
    """Yield ``(name, line, weak, loose)`` for every place that may be a use.

    ``weak`` marks a name inside a string. ``loose`` marks a place that an edge to
    a function of this name does not account for, because several have the name:
    ``run(save)`` is no call, ``api.save`` in a script is linked by its last word
    only, and text in a string is not linked at all. The files that are used as a
    value are added to ``values``.
    """
    text = "\n" + source.text  # so that the first line also follows a line break
    aliases, modules = source.aliases, source.modules
    more = {*aliases, *modules}
    words = _WORDS if more else index.words
    lines, places = _positions(text, index.wanted, more, words)
    if not places:
        return

    python = source.path.endswith(_PYTHON)
    script = source.path.endswith(_SCRIPT)
    templates: list[tuple[int, int]] = []
    if python:
        spans = _python_spans(_closed(text))
    elif script:
        spans, templates = _script_spans(text)
    else:
        markup = source.path.endswith(_MARKUP)
        tokens = _MARKUP_TOKENS if markup else _OTHER_TOKENS
        spans = list(tokens.finditer(_closed(text)))
    starts = [span.start() for span in spans]
    bodies: dict[int, _Body] = {}  # a long string may hold many names
    definitions = in_file.definitions  # each is skipped once, in any part of a page
    # In Python a bare name is a variable of its own unless the file defines or
    # imports it, and `json.load` belongs to a package when `json` does.
    imports: dict[str, tuple[str, bool]] = {}
    exports: dict[int, tuple[str, set[int]]] = {}  # start of the span -> its parts
    if python:
        for span in spans:
            if span.lastgroup == "import":
                imports.update(_python_imports(span.group()))
    # what the builder resolved, under whatever name
    resolved = {imports[name][0] for _, name in in_file.imported if name in imports}

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    originals = set(aliases.values())  # `Card` of `import { Card as Base }`
    read: Optional[ScriptText] = None  # what the parser makes of a script

    def script_text() -> ScriptText:
        nonlocal read
        if read is None:
            read = ScriptText(source.text)
        return read

    def is_linked(line: int, start: int, called: bool) -> bool:
        """True where the parser makes an edge; ``called``: a call or an element."""
        if python or not script:
            return called
        column = start - lines[line - 1] - 1
        if called and script_text().is_searched(line, column):
            return True
        return script_text().is_linked(line, column)

    def is_declared(name: str, line: int, start: int, places: list[int]) -> bool:
        """True where the line has the name of the function that it declares."""
        until = lines[line] if line < len(lines) else len(text)
        if bisect_left(places, until) - bisect_left(places, lines[line - 1]) < 2:
            return True
        columns = script_text().names_at(line, name) if script else set()
        return not columns or start - lines[line - 1] - 1 in columns

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    bindings: Optional[Bindings] = None

    def span_at(start: int) -> Optional[_Span]:
        at = bisect_right(starts, start) - 1
        return spans[at] if at >= 0 and start < spans[at].end() else None

    def is_hidden(name: str) -> bool:
        """True when an import may not be what ``name`` stands for everywhere.

        In a template literal it never is taken for granted.
        """
        nonlocal bindings
        for start in places[name]:
            span = span_at(start)
            if span is not None and span.lastgroup != "export":
                continue  # `export default function (put, a) {` may make one
            if not _is_inside(templates, start):
                bindings = bindings or Bindings(text)
                if bindings.made_at(start):
                    return True
        return False

    for name, positions in places.items():
        hidden = name in aliases and name in index.names and is_hidden(name)
        for start in positions:
            end = start + len(name)
            span = span_at(start)
            line = bisect_left(lines, start)
            # HC-AI | ticket: FDD-TOOL-CODEMAP
            if (line, start - lines[line - 1] - 1, name) in source.linked:
                continue  # the builder put it in ``open`` when that is not all
            if name in modules and modules[name] not in values:
                if _is_value(text, start, end, span, python):
                    if not in_file.rebinds(name, line):
                        values.add(modules[name])
            if name in more and name not in aliases and name not in index.names:
                continue
            # HC-AI | ticket: FDD-TOOL-CODEMAP
            function = aliases.get(name, name)
            shared = function in index.shared
            if span is not None:
                if span.lastgroup == "string":
                    body = _string_body(span, python, bodies)
                    if _is_code_in_string(span, name, start, python, body):
                        linked = python and _is_linked_call(span, start, end)
                        items = {function, name} & index.names
                        if python and name in in_file.names:
                            first = max(0, start - _MAX_ALL)
                            linked = linked or _ALL.search(text, first, start)
                        # `put` may be the import or a function named `put`
                        for item in items:
                            loose = source.page or not linked
                            yield item, line, True, loose and item in index.shared
                    continue
                if span.lastgroup is None:
                    continue
                if name not in index.names and span.lastgroup != "export":
                    continue
                if span.lastgroup == "export":
                    if span.start() not in exports:
                        exports[span.start()] = _exported(span.group())
                    code, own = exports[span.start()]
                    place = start - span.start()
                    if code[place] == " " or _AFTER_AS.search(
                        code[max(0, place - 24) : place]
                    ):
                        continue  # in a comment or a string, or a new name
                    if place in own and name in in_file.names:
                        continue
                    # Passed on or put in an object: judged like any other code
                else:
                    # Under another name its uses cannot be recognised, unless the
                    # builder resolved them. A re-export is a use of its own.
                    renamed = _RENAMED.match(text, start)
                    local = renamed.group(2) if renamed else name
                    known = local == name or aliases.get(local) == name
                    known = known or (name, local) in in_file.imported
                    if python and not known:  # `import GET`, then `GET as put`
                        target = _python_imports(span.group()).get(local, ("",))[0]
                        known = target in resolved
                    if span.lastgroup == "reexport" or not known:
                        yield name, line, False, name in index.shared
                    continue
            if python or script:
                if (name, line) in definitions and text[start - 1] != ".":
                    if is_declared(name, line, start, positions):
                        definitions.discard((name, line))
                        continue
                if _is_binding(text, start, end, python):
                    if not (name in index.setters and text[start - 1] == "."):
                        continue
                if text.endswith(('".', "'."), 0, start):
                    continue  # a method of a string literal
            in_template = _is_inside(templates, start)
            in_page = in_template and source.page
            if name in aliases:
                linked = _CALLED.match(text, end) or (
                    not source.page and _ELEMENT.match(text, start - 1)
                )
                if shared:
                    linked = is_linked(line, start, bool(linked))
                loose = (source.page or shared) and not linked
                yield function, line, False, loose or (in_page and shared)
                member = text[start - 1] == "." and text[start - 3 : start] != "..."
                if name not in index.names or not (member or hidden or in_template):
                    continue
                shared = name in index.shared  # `store.put` is not the import
            if python and text[start - 1] == ".":
                owner = _OWNER.search(text, max(0, start - 80), start)
                if owner and _is_package(owner.group(1), imports, source.external):
                    continue
            elif python and name not in imports and not in_file.in_scope(name, line):
                if "*" not in imports:
                    continue
            loose = False
            if shared:
                if in_page or (script and text[start - 1] == "."):
                    loose = True
                elif source.page and not script:
                    # The markup: `onclick="api.save()"`, `{{ save(row) }}`. The
                    # edges are those of the scripts and say nothing about it.
                    loose = True
                else:
                    called = bool(_CALLED.match(text, end))
                    if script:
                        if _ELEMENT.match(text, start - 1) or (
                            name not in originals and _PART.match(text, start - 1)
                        ):
                            called = True
                        loose = not is_linked(line, start, called)
                    else:
                        loose = not called and not in_file.is_header(line)
            yield name, line, False, loose


# HC-AI | ticket: FDD-TOOL-CODEMAP
@dataclass
class _TemplatePart:
    """Text or a string in a template literal, used like the match of a string.

    ``group`` is the whole literal, which says whether this is markup or prose.
    """

    string: str
    begin: int
    stop: int
    literal: tuple[int, int]  # where it starts and ends
    counts: bool  # every name in it does, also in prose
    lastgroup: str = "string"

    def start(self) -> int:
        return self.begin

    def end(self) -> int:
        return self.stop

    def group(self) -> str:
        return self.string[self.literal[0] : self.literal[1]]


_Span = Union[re.Match, _TemplatePart]


def _script_spans(source: str) -> tuple[list[_Span], list[tuple[int, int]]]:
    """The tokens of a script, and where template literals with code in them are.

    What is in `${...}` is code, but a string in there may be put in the markup
    around it: `<b ${on ? 'data-action="save"' : ""}>`. All its names count, and so
    do those in a literal that has others in it or that CBM does not understand.
    """
    spans: list[_Span] = []
    templates: list[tuple[int, int]] = []
    marked, literals = read_templates(source)
    for token in _SCRIPT_TOKENS.finditer(_closed(marked)):
        text, place = token.group(), token.span()
        if token.lastgroup == "regex":
            continue
        if INNER not in text and not (text[0] == "`" and "${" in text):
            spans.append(token)
            continue
        templates.append(place)
        for start, end, quoted in literals.get(place, [(*place, True)]):
            counts = quoted or INNER in text
            spans.append(_TemplatePart(source, start, end, place, counts))
    return spans, templates


def _is_inside(ranges: list[tuple[int, int]], position: int) -> bool:
    at = bisect_right(ranges, (position, float("inf"))) - 1  # no key= in Python 3.9
    return at >= 0 and position < ranges[at][1]


def _python_spans(text: str) -> list[re.Match]:
    """The tokens of a Python file.

    A string that starts its line is a docstring, which names no use, unless it is
    part of an expression: an argument, a value in a dict, something to strip().
    """
    spans: list[re.Match] = []
    value = None  # the last such string that is part of an expression
    for span in _PYTHON_TOKENS.finditer(text):
        if span.lastgroup is None and text[span.start()] == "\n":
            before, at = span.start(), len(spans)
            while before:
                if (
                    at
                    and spans[at - 1].end() == before
                    and (text[spans[at - 1].start()] == "#")
                ):
                    at -= 1  # a comment is no code
                    before = spans[at].start()
                elif text[before - 1].isspace():
                    before -= 1
                else:
                    break
            after = span.end()
            while text[after : after + 1].isspace():
                after += 1
            if (
                text.endswith(_OPENS_VALUE, 0, before)
                or _VALUE_GOES_ON.match(text, after)
                or (value and value.end() == before)  # `"""a""" """b"""`
            ):
                quote = _QUOTE.search(text, span.start())
                span = value = _PYTHON_TOKENS.match(text, quote.start())
        spans.append(span)
    return spans


def _closed(text: str) -> str:
    """``text`` without the comment openers that nothing closes.

    Same length, so positions hold. Each of them would make the search for its end
    run to the end of the file.
    """
    for opener, closer, blank in (("/*", "*/", "/ "), ("<!--", "-->", "<!  ")):
        last = max(text.rfind(closer), 0)
        if text.find(opener, last) >= 0:
            text = text[:last] + text[last:].replace(opener, blank)
    return text


def _is_value(
    text: str, start: int, end: int, span: Optional[_Span], python: bool
) -> bool:
    """True when the name of a module stands alone: `run(tasks)`, `tasks[name]`."""
    if span is not None and span.lastgroup != "export":
        return False
    if text[start - 1] == "." and not text.endswith("...", 0, start):
        return False
    if _MEMBER.match(text, end):
        return False
    return span is not None or not _is_binding(text, start, end, python)


def _is_package(owner: str, imports: dict[str, tuple[str, bool]], outside: set) -> bool:
    """True when ``owner`` in ``owner.name`` is a package or class from outside.

    Not every name that is imported from outside is: ``g`` of Flask and Streamlit's
    ``st.session_state`` hold objects of the project.
    """
    root, _, rest = owner.partition(".")
    target, picked = imports.get(root, ("", False))
    if target not in outside:
        return False
    if rest:
        return owner in outside or owner == "os.path"
    return not picked or root[:1].isupper()


def _positions(
    text: str, names: set[str], more: set[str], pattern: re.Pattern
) -> tuple[list[int], dict[str, list[int]]]:
    """Return ``(where each line starts, {name: where it stands as a word})``.

    ``names`` holds the line break as well, and so does the list of words: every
    word is looked at once.
    Only the few lines with a match are then searched for the exact position.
    """
    words = pattern.findall(text)
    if more:
        words = [word for word in words if word in names or word in more]
    else:
        words = [word for word in words if word in names]
    line = 0
    hits: list[tuple[int, str]] = []
    for word in words:
        if word == "\n":
            line += 1
        else:
            hits.append((line, word))
    starts: list[int] = []
    found: dict[str, list[int]] = {}
    if hits:
        starts = [match.start() for match in _LINE_BREAK.finditer(text)]
        ends = [*starts[1:], len(text)]
        on_line: dict[int, dict[str, None]] = {}
        for line, word in hits:
            on_line.setdefault(line, {})[word] = None
        for line, wanted in on_line.items():
            begin, end = starts[line - 1], ends[line - 1]
            if len(wanted) > _FEW_WORDS:
                # one search for each word of a minified line would take too long
                for run in _RUN.finditer(text, begin, end):
                    if run[0] in wanted:
                        found.setdefault(run[0], []).append(run.start())
                continue
            for word in wanted:
                start = text.find(word, begin, end)
                while start >= 0:
                    after = start + len(word)
                    joined = _joins(text[start - 1]) or _joins(text[after : after + 1])
                    if not joined:
                        found.setdefault(word, []).append(start)
                    start = text.find(word, after, end)
    return starts, found


def _joins(char: str) -> bool:
    """True when ``char`` next to a word makes it part of a longer one."""
    return char.isalnum() or char in ("_", "$")


# HC-AI | ticket: FDD-TOOL-CODEMAP
def _exported(statement: str) -> tuple[str, set[int]]:
    """The code of an export statement, and where it only gives a name its own.

    Comments and strings are blank in the code; the positions stay the same.
    """

    def blank(match: re.Match) -> str:
        return " " * len(match.group())

    code = _NOT_CODE.sub(blank, statement)
    if "{" not in code:
        return code, {match.start(1) for match in _ALONE.finditer(code)}
    rest, count = code, 1
    while count:
        rest, count = _BRACKETS.subn(blank, rest)
    return code, {
        match.start(2)
        for match in _LISTED.finditer(rest)
        if match.group(1) in (None, match.group(2))
    }


def _python_imports(statement: str) -> dict[str, tuple[str, bool]]:
    """``{local name: (dotted target, picked out of a module with from)}``."""
    module, _, listed = statement.partition("import")
    module = module.replace("from", "", 1).strip()
    result: dict[str, tuple[str, bool]] = {}
    for part in re.sub(r"\#[^\n]*|[()\\]", " ", listed).split(","):
        words = part.split()
        if not words:
            continue
        target = f"{module}.{words[0]}" if module else words[0]
        if len(words) == 3:  # x as y
            result[words[2]] = target, bool(module)
        else:
            local = words[0] if module else words[0].split(".")[0]
            result[local] = target, bool(module)
    return result


def _is_binding(text: str, start: int, end: int, python: bool) -> bool:
    """True when the name is declared or assigned here, not used."""
    before = text[max(0, start - 24) : start]
    if _DECLARES.search(before):
        return True
    # `x = 1`, `x => y`, `<Row x={1} />`, `f(x=1)`
    if _ASSIGNED.match(text, end) and not _TYPE_OF.search(before):
        return True
    if python:
        return False
    if before.endswith("</"):
        return True  # the closing tag of an element already counted
    previous = before.rstrip()[-1:]
    # an object key, a typed parameter or a field: `{ save: ... }`, `(save: Fn)`
    return bool(_KEY.match(text, end)) and previous in ("", "{", ",", "(", ";", "}")


# HC-AI | ticket: FDD-TOOL-CODEMAP
@dataclass
class _Body:
    """What is between the quotes of a string."""

    text: str
    markup: bool  # or many lines, outside of Python
    query: bool


def _string_body(span: _Span, python: bool, bodies: dict[int, _Body]) -> _Body:
    start = span.literal[0] if isinstance(span, _TemplatePart) else span.start()
    if start not in bodies:
        text = span.group().strip("\"'`")
        markup = not python and ("<" in text or "\n" in text)
        bodies[start] = _Body(text, markup, _QUERY.match(text) is not None)
    return bodies[start]


def _is_code_in_string(
    span: _Span, name: str, start: int, python: bool, body: _Body
) -> bool:
    """True when a name in a string literal looks like code rather than prose.

    That is: the end of a dotted or slashed name (``"app.tasks.send"``), a call
    (``"save()"``), code in a template (``${save}``, ``<a onclick=``), or a value
    in a statement (``"return api.save"``). ``"see package.json"`` is prose.
    """
    text, end = span.string, start + len(name)
    if body.markup or _CALL_IN_STRING.match(text, end):
        return True
    if isinstance(span, _TemplatePart) and span.counts:
        return True
    if text.rfind("{", span.start(), start) > text.rfind("}", span.start(), start):
        return True
    if not body.query and _VALUE_ENDS.match(text, end):
        before = text[max(span.start() + 1, start - 80) : start]
        before = before.replace("\\n", "\n")
        if _VALUE.search(before) or _MEMBER_VALUE.search(before):
            if not _IN_QUERY.search(before) and not _IN_URL.search(before):
                return True
    if not body.text.endswith((name, f"{name}()")) or re.search(r"\s", body.text):
        return False
    return not (python and _is_python_key(span))


# HC-AI | ticket: FDD-TOOL-CODEMAP
def _is_linked_call(span: _Span, start: int, end: int) -> bool:
    """True for ``save`` in f"{save(row)}", which the parser reads as code.

    With a quote or another brace before the name, or the "{" far away, it may be
    text, as in f"{on and '<b onclick=save()>'}".
    """
    text, first = span.string, span.start()
    brace = text.rfind("{", max(first, start - _MAX_IN_BRACES), start)
    if brace < 0 or not _CALLED.match(text, end):
        return False
    if not _UNQUOTED.fullmatch(text, brace + 1, start):
        return False
    prefix = _F_STRING.search(text[max(0, first - 3) : first])
    return prefix is not None and text[brace - 1] != "{"


def _is_python_key(match: _Span) -> bool:
    """True for ``row["name"]``, ``{"name": ...}`` and ``row.get("name")``."""
    text, start, end = match.string, match.start(), match.end()
    if _DICT_KEY.match(text, end):
        return True
    if text.endswith("[", 0, start):  # `["name", ...]` is a list, not a lookup
        return _joins(text[start - 2]) or text[start - 2] in ")]}\"'"
    return text.endswith((".get(", ".pop("), 0, start)


def _posix(path: str) -> str:
    return path.replace("\\", "/")
