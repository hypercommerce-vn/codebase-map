# HC-AI | ticket: FDD-TOOL-CODEMAP
"""JavaScript inside HTML pages (``language: html``).

Each inline ``<script>`` of an ``.html`` / ``.htm`` file is handed to the TS/JS
parser on its own, padded with blank lines so that every line number is the
one in the HTML file.

Skipped: scripts with ``src`` (browsers ignore their inline text), scripts
whose type is not JavaScript (JSON, templates, import maps), scripts inside
HTML comments, and minified lines. Pages exported by Codebase Map itself are
left out by the builder (``is_codebase_map_export``).
"""

from __future__ import annotations

import re
import zlib
from pathlib import Path

from codebase_map.graph.models import Edge, EdgeType, LayerType, Node
from codebase_map.parsers.typescript_parser import _CALL_BLOCKLIST, TypeScriptParser

# The builder matches extensions case-sensitively; Windows tools write .HTM
HTML_EXTENSIONS = (".html", ".htm", ".HTML", ".HTM")

# Comments and raw-text elements are matched first, so a <script> written
# inside them is not taken for one. Not html.parser: what it makes of
# comments and <textarea> differs between Python patch releases.
_ELEMENT = re.compile(
    r"<!--(?:-?>|.*?(?:--!?>|\Z))"
    r"|<(?P<raw>style|textarea|title)(?=[\s/>]).*?(?:</(?P=raw)(?=[\s/>])|\Z)"
    r"|<script(?P<attrs>(?=[\s/>])(?:[^>\"']|\"[^\"]*\"|'[^']*')*)>"
    r"(?P<body>.*?)(?:</script(?=[\s/>])|\Z)",
    re.DOTALL | re.IGNORECASE,
)
_ATTRIBUTE = re.compile(
    r"(?P<name>[^\s\"'>/=]+)"
    r"(?:\s*=\s*(?:\"(?P<dq>[^\"]*)\"|'(?P<sq>[^']*)'|(?P<bare>[^\s\"'>]+)))?"
)

# <script type="..."> values that hold JavaScript; "" is a missing or empty type.
# text/babel and text/jsx are how single-file React pages mark their code.
_JS_TYPES = {
    "",
    "module",
    "text/javascript",
    "application/javascript",
    "application/x-javascript",
    "text/ecmascript",
    "application/ecmascript",
    "text/babel",
    "text/jsx",
}

# Minified: a long line with code written without spaces (`){`, `}var`, `n=>n`)
# at least once every _MINIFIED_DENSITY characters. Long lines of hand-written
# code have the spaces, and lines of embedded data or CSS have no such syntax.
_MINIFIED_LENGTH = 500
_MINIFIED_DENSITY = 200
_MINIFIED_SYNTAX = re.compile(
    r"\)\{|[^\s]=>[^\s]|[;{})](?:return|var|let|const|function|if|for|throw|this)\b"
)

# What makes the JS parser slow on a page that embeds its data. Unbroken runs
# (base64, hex) become a checksum, so a change in them still changes the
# function's fingerprint; "//" in a URL costs a scan to the end of the line.
_DATA_RUN = re.compile(r"[\w$+/=]{100,}")
_URL = re.compile(r"\b(https?|wss?)://")

# str.splitlines() also breaks on these; an editor counts them as text.
_NOT_LINE_BREAKS = re.compile("[\v\f\x1c-\x1e\x85\u2028\u2029]")

# `form.reset(` is not a call of the page's own reset(), but the JS parser
# reports both as "reset". The name gets a suffix before parsing so the two can
# be told apart after it. `window.reset(` is the page's own function, and in
# `...rows(` the dots are a spread.
_MEMBER_CALL = re.compile(
    r"(?P<keep>@[\w$.]*|(?<![\w$.])(?:window|globalThis|self)\s*\??)?"
    r"(?<!\.)\.\s*(?P<name>[A-Za-z_$][\w$]*)(?=\s*(?:\?\.\s*)?\()"
)
_MEMBER_SUFFIX = "__cbm_member__"

# What export_html has written since v1.0: its title, then the graph data.
_EXPORT_TITLE = "<title>Codebase Map — "
_EXPORT_DATA = '\nconst DATA = {"project": '


def is_codebase_map_export(path: Path) -> bool:
    """True for an HTML map written by ``codebase-map generate``."""
    if path.suffix not in HTML_EXTENSIONS:
        return False
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return _EXPORT_TITLE in source and _EXPORT_DATA in source


class HtmlParser(TypeScriptParser):
    """Runs the TS/JS parser on the scripts written inside an HTML page."""

    member_suffix = _MEMBER_SUFFIX

    def supported_extensions(self) -> list[str]:
        return list(HTML_EXTENSIONS)

    def _parse_source(
        self, source: str, file_path: Path, base_module: str
    ) -> tuple[list[Node], list[Edge]]:
        # Scripts are parsed one by one: an unclosed brace or comment ends with
        # its own script, as it does in a browser.
        nodes: list[Node] = []
        edges: list[Edge] = []
        minified: list[int] = []
        for first_line, body in _inline_scripts(source):
            lines = body.split("\n")
            for index, line in enumerate(lines):
                if _is_minified(line):
                    minified.append(first_line + index)
                    lines[index] = ""
            padded = "\n" * (first_line - 1) + _prepare("\n".join(lines))
            found = super()._parse_source(padded, file_path, base_module)
            nodes.extend(found[0])
            edges.extend(found[1])
        if minified:
            where = ", ".join(map(str, minified[:5])) + (", ..." * (len(minified) > 5))
            print(f"[WARN] {file_path}: skipped minified code on line {where}")
        return nodes, edges

    def _link_calls(self, nodes: list[Node], edges: list[Edge]) -> list[Edge]:
        """Point calls at the page's own functions, across its scripts.

        Other targets (``fetch``, ``getElementById``) keep their bare name, as
        in ``.js`` files. A method call that shares its name with a page
        function gets no edge: ``form.reset()`` is far more common than
        ``utils.reset()`` with ``utils = { reset }``. Methods written in an
        object of the page (``App.reset()``) are linked first.
        """
        own = {node.name: node.id for node in nodes if not node.parent_class}
        linked: list[Edge] = []
        for edge in super()._link_calls(nodes, edges):
            if edge.edge_type is not EdgeType.IMPORTS:
                name = edge.target.removesuffix(_MEMBER_SUFFIX)
                if name == edge.target:
                    edge.target = own.get(name, name)
                elif name in own:
                    continue
                else:
                    edge.target = name
            linked.append(edge)
        return linked

    def _module_id(self, file_path: Path, base_module: str) -> str:
        """Keep the extension, so index.html and index.js do not share ids."""
        return super()._module_id(file_path, base_module) + file_path.suffix

    def _infer_layer(self, file_path: Path) -> LayerType:
        """A page's functions are UI code, like the .tsx/.jsx fallback."""
        layer = super()._infer_layer(file_path)
        return LayerType.UTIL if layer is LayerType.UNKNOWN else layer


def _inline_scripts(source: str) -> list[tuple[int, str]]:
    """(line in the page, text) of every inline JavaScript element."""
    scripts: list[tuple[int, str]] = []
    for match in _ELEMENT.finditer(source):
        if match["body"] is None:
            continue
        attrs: dict[str, str] = {}
        for attr in _ATTRIBUTE.finditer(match["attrs"]):
            value = attr["dq"] or attr["sq"] or attr["bare"] or ""
            attrs.setdefault(attr["name"].lower(), value)
        kind = attrs.get("type", "").split(";")[0].strip().lower()
        if "src" not in attrs and kind in _JS_TYPES:
            line = source.count("\n", 0, match.start("body")) + 1
            scripts.append((line, match["body"]))
    return scripts


def _is_minified(line: str) -> bool:
    if len(line) < _MINIFIED_LENGTH:
        return False
    return len(_MINIFIED_SYNTAX.findall(line)) * _MINIFIED_DENSITY >= len(line)


def _prepare(text: str) -> str:
    """Script text for the JS parser, with the same number of lines."""
    text = _NOT_LINE_BREAKS.sub(" ", text)
    text = _DATA_RUN.sub(lambda run: f"_{zlib.crc32(run[0].encode()):x}", text)
    text = _URL.sub(r"\1:  ", text)
    return _MEMBER_CALL.sub(_mark_member, text)


def _mark_member(match: re.Match[str]) -> str:
    # `.catch(` stays as it is: the JS parser drops it as a keyword
    if match["keep"] or match["name"] in _CALL_BLOCKLIST:
        return match[0]
    return match[0] + _MEMBER_SUFFIX
