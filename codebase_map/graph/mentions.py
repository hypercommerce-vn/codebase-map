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
from typing import Any, Iterator, Optional

from codebase_map.config import DEFAULT_EXCLUDE_DIRS, Config
from codebase_map.fingerprint import HASH_LENGTH
from codebase_map.graph.models import EdgeType, Graph, Node, NodeType
from codebase_map.parsers.base import decode_source
from codebase_map.parsers.html_parser import HTML_EXTENSIONS, is_map_content, split_page

MAX_PLACES = 5  # places kept per name; the total is always kept

# Why a file is in ``unread``
UNSUPPORTED = "unsupported"  # no parser for this kind of file
NOT_IN_SOURCES = "not_in_sources"  # readable, but the config does not include it
SYNTAX_ERROR = "syntax_error"  # the parser gave up on it
UNREADABLE = "unreadable"  # cannot be opened or decoded
TOO_LARGE = "too_large"  # listed, but not searched for names

_PYTHON = (".py",)
_SCRIPT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
_MARKUP = HTML_EXTENSIONS + (".vue", ".svelte", ".astro", ".mdx", ".ejs", ".hbs")
_MARKUP += (".jinja", ".j2", ".twig", ".erb", ".cshtml", ".razor", ".handlebars")
_MARKUP += (".njk", ".pug", ".phtml")
_C_LIKE = (".dart", ".swift", ".php", ".rs", ".java", ".kt", ".kts", ".go", ".cs")
_C_LIKE += (".c", ".cc", ".cpp", ".h", ".hpp", ".m", ".mm", ".scala", ".groovy")
_OTHER = (".rb", ".ex", ".exs", ".lua", ".r", ".jl", ".pl", ".sql", ".ipynb", ".gs")
_CODE = _PYTHON + _SCRIPT + _MARKUP + _C_LIKE + _OTHER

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
    # STACK-103: (line, column, word) of every name that has an edge of its own
    linked: set[tuple[int, int, str]] = field(default_factory=set)
    # ... and where a function that has an edge is also put somewhere unknown
    open: set[tuple[int, int, str]] = field(default_factory=set)
    # the variables and attributes that functions are kept in (``_KeptIn``)
    kept: Any = None
    page: bool = False  # part of an HTML page CBM read


# ─────────────────────────────────────────────────────────────────────
# Files CBM does not read
# ─────────────────────────────────────────────────────────────────────
def find_unread(
    config: Config, read: dict[str, dict[str, Any]], failures: dict[str, str]
) -> tuple[dict[str, dict[str, str]], list[SourceText]]:
    """Return ``({path: {reason, hash}}, texts)`` for code CBM did not read.

    ``read`` holds the files the parsers were given, ``failures`` those they
    could not parse. ``exclude`` and ``exclude_dirs`` of the config apply, and so do
    the usual dependency and build folders, hidden folders and CBM's own output
    folder. A file that is too large keeps its entry but has no text.
    """
    unread = {
        path: {"reason": reason, "hash": read[path]["hash"]}
        for path, reason in failures.items()
    }
    texts: list[SourceText] = []
    closed: list[str] = []  # folders that may not be listed
    for path, full in _code_files(config, closed):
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
    return dict(sorted(unread.items())), texts


def _code_files(config: Config, closed: list[str]) -> Iterator[tuple[str, str]]:
    """Every code file under the project root that the config does not exclude.

    Folders that cannot be opened are added to ``closed``.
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

    def note(error: OSError) -> None:
        folder = os.path.relpath(error.filename, root).replace(os.sep, "/")
        closed.append(f"{folder}/")

    for dirpath, dirnames, filenames in os.walk(root, onerror=note):
        folder = os.path.relpath(dirpath, root).replace(os.sep, "/")
        prefix = "" if folder == "." else f"{folder}/"
        dirnames[:] = [
            name
            for name in sorted(dirnames)
            if name not in _SKIP_DIRS
            and not name.startswith(".")
            and prefix + name != output
            and not excluded(prefix + name, name)
        ]
        for name in filenames:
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
_RENAMED = re.compile(r"([\w$]+)(?:\s+as\s+|\s*:\s*)([\w$]+)")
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
# What makes a name a call or an element; `<Name` is seen from what is before it
_CALLED = re.compile(r"\s*(?:<[^<>()=;\n]*>\s*)?(?:\?\.)?\(")
_MEMBER = re.compile(r"\s*(?:\?\.(?!\[)|\.(?!__dict__))")
_DICT_KEY = re.compile(r"\s*:")
_DECLARES = re.compile(r"\b(?:def|class|function\s*\*?|const|let|var)\s+$")


def find_mentions(
    graph: Graph, texts: list[SourceText]
) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """Return the names used without an edge, and the files used as a value.

    The first is ``{function name: {"total": n, "at": ["path:line", ...]}}``. The
    second holds the files that some code passes on or reads as one object, as in
    ``Object.values(handlers)`` or ``inspect.getmembers(tasks)``: any function in
    them may be called.

    A place counts when it names the function and nothing in the graph accounts
    for it: not the definition, an import or a comment, and not a line inside a
    function that has an edge to a function of that name. Places are per name,
    not per function, because a name is all an unlinked place gives.
    """
    index = _GraphIndex(graph)
    # Code CBM read says the most, then other code, then words in a string
    found: dict[str, set[tuple[int, str, int]]] = {}
    values: set[str] = set()
    for source in texts:
        in_file = _FileIndex(index, source)
        for part in _parts(source):
            for name, line, weak, loose in _names_in(part, index, in_file, values):
                if not loose and in_file.explains(name, line):
                    continue
                rank = 2 if weak else int(not source.parsed)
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

    def __init__(self, graph: Graph) -> None:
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
        }
        plain = all(name.isascii() for name in self.names)
        self.words = _ASCII_WORDS if plain else _WORDS
        self.shared = {name for name, total in count.items() if total > 1}

        self.used: dict[str, set[str]] = {}  # node id -> names it has an edge to
        # node id -> names of calls on an object that no edge could be made for
        self.missed: dict[str, set[str]] = {}
        self.imported: dict[str, set[str]] = {}  # file -> names imported as edges
        for edge in graph.edges:
            target = graph.nodes.get(edge.target)
            if edge.edge_type is EdgeType.IMPORTS:
                path = edge.metadata.get("file", "")
                if target:
                    self.imported.setdefault(path, set()).add(target.name)
            elif target is None:
                owner, _, name = edge.target.rpartition(".")
                if owner and name in self.names:
                    self.missed.setdefault(edge.source, set()).add(name)
            elif edge.source != edge.target:
                self.used.setdefault(edge.source, set()).add(target.name)
        self.module_calls = {
            path: {graph.nodes[i].name for i in info.get("calls", ())}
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
        self._outer: list[int] = []  # the closest node before that may hold this one
        for node in self.nodes:
            at = len(self._outer) - 1
            while at >= 0 and self.nodes[at].line_end < node.line_start:
                at = self._outer[at]
            self._outer.append(at)
        self._module_calls = index.module_calls.get(source.path, set())
        self._module_missed = source.missed
        self.imported = index.imported.get(source.path, set())
        self._lines = source.text.split("\n") if self.nodes else []

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # STACK-103: a class of 2000 methods must not be read 2000 times
    def _around(self, line: int) -> list[Node]:
        """The nodes that hold this line, the outer ones first."""
        found = []
        at = bisect_right(self._starts, line) - 1
        while at >= 0:
            if line <= self.nodes[at].line_end:
                found.append(self.nodes[at])
            at = self._outer[at]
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
        around = self._around(line)
        after = bisect_right(self._starts, line)
        if after < len(self.nodes) and self._lines[line - 1].lstrip().startswith("@"):
            around.append(self.nodes[after])  # a decorator of the next function
        index = self._index
        if any(name in index.missed.get(node.id, ()) for node in around):
            return False
        if any(name in index.used.get(node.id, ()) for node in around):
            return True
        # Inside the function itself: recursion, unless another function has the
        # same name — `login() { return api.login() }` is about the other one.
        if name not in index.shared and any(node.name == name for node in around):
            return True
        if around or name in self._module_missed:
            return False
        return name in self._module_calls

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def reaches(self, name: str, line: int) -> bool:
        """True when the code of this line itself has an edge to ``name``.

        An edge of the class around a method does not count: reading a table in
        the method is news.
        """
        around = self._around(line)
        if not around:
            return name in self._module_calls
        return name in self._index.used.get(around[-1].id, ())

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
    ``run(save)`` is no call, and ``api.save`` in a script is linked by its last
    word only. The files that are used as a value are added to ``values``.
    """
    text = "\n" + source.text  # so that the first line also follows a line break
    aliases, modules = source.aliases, source.modules
    kept, linked = source.kept, source.linked
    more = {*aliases, *modules}
    if kept:
        more.update(kept.names, kept.members)
        search = _KeptSearch(kept, in_file, text, source.external)
    words = index.words if "".join(more).isascii() else _WORDS
    lines, places = _positions(text, index.wanted, more, words)
    if not places:
        return

    python = source.path.endswith(_PYTHON)
    asked: dict[str, set[int]] = {}  # modules used as a value, for the scopes
    script = source.path.endswith(_SCRIPT)
    if python:
        tokens = _PYTHON_TOKENS
    elif script:
        tokens = _SCRIPT_TOKENS
    else:
        markup = source.path.endswith(_MARKUP)
        tokens = _MARKUP_TOKENS if markup else _OTHER_TOKENS
    spans = [s for s in tokens.finditer(_closed(text)) if s.lastgroup != "regex"]
    starts = [span.start() for span in spans]
    definitions = in_file.definitions  # each is skipped once, in any part of a page
    # In Python a bare name is a variable of its own unless the file defines or
    # imports it, and `json.load` belongs to a package when `json` does.
    imports: dict[str, tuple[str, bool]] = {}
    exports: dict[int, tuple[str, set[int]]] = {}  # start of the span -> its parts
    if python:
        for span in spans:
            if span.lastgroup == "import":
                imports.update(_python_imports(span.group()))

    for name, positions in places.items():
        for start in positions:
            end = start + len(name)
            at = bisect_right(starts, start) - 1
            span = spans[at] if at >= 0 and start < spans[at].end() else None
            line = bisect_left(lines, start)
            if linked and (line, start - lines[line - 1] - 1, name) in linked:
                if (line, start - lines[line - 1] - 1, name) in source.open:
                    yield name, line, False, True
                continue
            if kept:
                for function in search.at(name, start, line, span, imports):
                    yield function, line, False, True
            if name in modules and modules[name] not in values:
                if _is_value(text, start, end, span, python):
                    if not in_file.rebinds(name, line):
                        values.add(modules[name])
                    elif kept:  # the scopes know better
                        asked.setdefault(name, set()).add(line)
            if name in more and name not in aliases and name not in index.names:
                continue
            if span is not None:
                if name not in index.names or span.lastgroup is None:
                    continue
                if span.lastgroup == "string":
                    if _is_code_in_string(span, name, start, python):
                        loose = source.page and name in index.shared
                        yield name, line, True, loose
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
                    known = name in aliases.values() or name in in_file.imported
                    if span.lastgroup == "reexport" or (
                        not known and name in _renamed(span.group())
                    ):
                        yield name, line, False, False
                    continue
            if python or script:
                if (name, line) in definitions and text[start - 1] != ".":
                    definitions.discard((name, line))
                    continue
                if _is_binding(text, start, end, python):
                    if not (name in index.setters and text[start - 1] == "."):
                        continue
                if text.endswith(('".', "'."), 0, start):
                    continue  # a method of a string literal
            if name in aliases:
                loose = source.page and not _CALLED.match(text, end)
                yield aliases[name], line, False, loose
                continue
            if python and text[start - 1] == ".":
                owner = _OWNER.search(text, max(0, start - 80), start)
                if owner and _is_package(owner.group(1), imports, source.external):
                    continue
            elif python and name not in imports and not in_file.in_scope(name, line):
                if "*" not in imports:
                    continue
            loose = False
            if name in index.shared:
                if script and text[start - 1] == ".":
                    loose = True
                elif source.page and not script:
                    # The markup: `onclick="api.save()"`, `{{ save(row) }}`. The
                    # edges are those of the scripts and say nothing about it.
                    loose = True
                elif not _CALLED.match(text, end) and text[start - 1] != "<":
                    loose = not in_file.is_header(line)
            yield name, line, False, loose

    if kept:
        for function, line in search.rest(asked):
            yield function, line, False, True
        values.update(modules[name] for name in search.values)


# HC-AI | ticket: FDD-TOOL-CODEMAP
# STACK-103: `TABLE = {"a": save}` has an edge to `save`, but who takes it out of
# TABLE is not known. Every place that may read TABLE is listed, unless the scopes
# of Python say that the name is another variable there.
_WRITTEN = re.compile(
    r"\s*(?:(?:[-+*/|&^%@]|//|\*\*|<<|>>)?=(?!=)|\[[^\[\]\n]*\]\s*=(?!=)"
    r"|\.(?:append|appendleft|add|insert|extend|extendleft|update|clear|remove"
    r"|discard)\()"
)
_TYPED_FIELD = re.compile(r"\n[ \t]*[\w.]+$")
# `getattr(bus, "handler")`, `vars(bus)["handler"]`: names an attribute in a string
_LOOKED_UP = re.compile(
    r"(?:\b(?:getattr|hasattr|methodcaller)\([^\n]*,|\battrgetter\("
    r"|(?:\b__dict__|\bsession_state|\bglobals\(\)|\blocals\(\)|\bvars\([^()\n]*\))"
    r"(?:\[|\.(?:get|pop)\())\s*$"
)
_DOTTED_PATH = re.compile(r"[\"'][\w.]*\w[.:]\w+[\"']")  # "app.TOOLS", "app:TOOLS"
# A line that hands on or keeps what it reads, or is a part of a longer statement
_MOVED = re.compile(
    r"\s*(?:return|yield|for|async|with|await)\b|[^=!<>]=(?!=)|[,(\[{]\s*(?:\#.*)?$"
)


class _KeptSearch:
    """Finds the places of one file that read what functions are kept in."""

    def __init__(
        self, kept: Any, in_file: _FileIndex, text: str, external: set[str]
    ) -> None:
        self._kept = kept
        self._in_file = in_file
        self._text = text
        self._external = external
        self._asked: dict[str, set[int]] = {}
        # (first word of the owner, line, functions if that word is a variable)
        self._doubts: list[tuple[str, int, set[str]]] = []
        self.values: set[str] = set()  # names of modules that are used as a value

    def at(
        self,
        name: str,
        start: int,
        line: int,
        span: Optional[re.Match],
        imports: dict[str, tuple[str, bool]],
    ) -> list[str]:
        """The functions that are read here through an attribute.

        The bare names are looked at together, in ``rest``.
        """
        kept, text, end = self._kept, self._text, start + len(name)
        inside = span is not None
        if inside and span.lastgroup != "string":
            return []
        if inside and _DOTTED_PATH.fullmatch(span.group()) and text[end] in "\"'":
            return self._new(kept.members.get(name, ()), line, True)
        member = text[start - 1] == "." and not text.endswith("...", 0, start)
        if not member:
            if name in kept.names and not _is_binding(text, start, end, True):
                self._asked.setdefault(name, set()).add(line)
            if (
                inside
                and name in kept.members
                and _LOOKED_UP.search(text, max(0, span.start() - 120), span.start())
            ):
                if span.group().strip("\"'") == name:
                    return self._new(kept.members[name], line, True)
            return []
        if name not in kept.members or _WRITTEN.match(text, end):
            return []
        if inside and not _in_braces(span, start):
            return []
        if _KEY.match(text, end) and _TYPED_FIELD.search(text, 0, start):
            return []  # `self.handler: Callable`
        match = _OWNER.search(text, max(0, start - 80), start)
        owner = match.group(1) if match else ""
        functions, other = kept.member(owner, name)
        if owner and functions and _is_package(owner, imports, self._external):
            functions, other = set(), functions | other
        if other:
            self._doubts.append((owner.split(".")[0], line, other))
        begin = text.rfind("\n", 0, start) + 1
        stop = text.find("\n", start)
        whole = text[begin : stop if stop >= 0 else len(text)]
        return self._new(functions, line, bool(_MOVED.search(whole)))

    def rest(self, modules: dict[str, set[int]]) -> Iterator[tuple[str, int]]:
        """What is read by a bare name, once the scopes of the file are known."""
        lines = {line for _, line, _ in self._doubts}
        lines.update(*self._asked.values(), *modules.values())
        if not lines:
            return
        roots = {root for root, _, _ in self._doubts}
        wanted = {*self._asked, *modules, *roots}
        outer: set[tuple[str, int]] = set()  # not a variable of a function there
        for name, line, what, moved in self._kept.reads(wanted, lines):
            if what != "class":
                outer.add((name, line))
            if name in self._asked:
                for item in self._new(self._kept.functions(name, what), line, moved):
                    yield item, line
            if line in modules.get(name, ()) and what != "class":
                self.values.add(name)
        for root, line, functions in self._doubts:
            if (root, line) not in outer:
                for item in self._new(functions, line, True):
                    yield item, line

    def _new(self, functions: set[str], line: int, moved: bool) -> list[str]:
        """Those that the code of this line has no edge to, or that it passes on."""
        if moved:
            return sorted(functions)
        return sorted(f for f in functions if not self._in_file.reaches(f, line))


def _in_braces(span: re.Match, start: int) -> bool:
    """True for a name in the braces of an f-string."""
    text = span.string
    prefix = text[max(0, span.start() - 2) : span.start()].lower()
    opened = text.rfind("{", span.start(), start)
    return "f" in prefix and opened > text.rfind("}", span.start(), start)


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
    text: str, start: int, end: int, span: Optional[re.Match], python: bool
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
        for line, word in dict.fromkeys(hits):
            begin, end = starts[line - 1], ends[line - 1]
            start = text.find(word, begin, end)
            while start >= 0:
                after = start + len(word)
                if not _joins(text[start - 1]) and not _joins(text[after : after + 1]):
                    found.setdefault(word, []).append(start)
                start = text.find(word, after, end)
    return starts, found


def _joins(char: str) -> bool:
    """True when ``char`` next to a word makes it part of a longer one."""
    return char.isalnum() or char in ("_", "$")


def _renamed(statement: str) -> set[str]:
    """Names of this project that an import list gives another name."""
    return {pair[0] for pair in _RENAMED.findall(statement) if pair[0] != pair[1]}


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


def _is_code_in_string(span: re.Match, name: str, start: int, python: bool) -> bool:
    """True when a name in a string literal looks like code rather than prose.

    That is: the end of a dotted or slashed name (``"app.tasks.send"``), a call
    (``"save()"``), or code in a template (``${save}``, ``<a onclick=``).
    """
    text = span.string
    if text.startswith("(", start + len(name)):
        return True
    if text.rfind("{", span.start(), start) > text.rfind("}", span.start(), start):
        return True
    body = span.group().strip("\"'`")
    if not python and ("<" in body or "\n" in body):
        return True
    if not body.endswith((name, f"{name}()")) or re.search(r"\s", body):
        return False
    return not (python and _is_python_key(span))


def _is_python_key(match: re.Match) -> bool:
    """True for ``row["name"]``, ``{"name": ...}`` and ``row.get("name")``."""
    text, start, end = match.string, match.start(), match.end()
    if _DICT_KEY.match(text, end):
        return True
    if text.endswith("[", 0, start):  # `["name", ...]` is a list, not a lookup
        return _joins(text[start - 2]) or text[start - 2] in ")]}\"'"
    return text.endswith((".get(", ".pop("), 0, start)


def _posix(path: str) -> str:
    return path.replace("\\", "/")
