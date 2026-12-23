# HC-AI | ticket: FDD-TOOL-CODEMAP
"""JavaScript inside HTML pages.

Extends the TS/JS parser to ``.html`` / ``.htm`` files: each inline
``<script>`` is handed to that parser on its own, padded with blank lines so
that every line number is the one in the HTML file.

Skipped: scripts with ``src`` (browsers ignore their inline text), scripts
whose type is not JavaScript (JSON, templates, import maps), scripts inside
HTML comments, and minified code. Pages exported by Codebase Map itself are
left out by the builder (``is_codebase_map_export``).
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

from codebase_map.graph.models import Edge, EdgeType, LayerType, Node
from codebase_map.parsers.typescript_parser import _CALL_BLOCKLIST, TypeScriptParser

HTML_EXTENSIONS = (".html", ".htm")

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

# A line is minified when it is this long and has function syntax at least once
# every _MINIFIED_DENSITY characters. D3's bundle has it every ~60 characters;
# a line of embedded data (JSON, base64) has next to none and is kept.
_MINIFIED_LENGTH = 500
_MINIFIED_DENSITY = 200
_FUNCTION_SYNTAX = re.compile(r"\bfunction\b|=>|\breturn\b")

# Embedded data without a break (base64, hex). It holds no code, and the call
# pattern of the JS parser takes quadratic time on it.
_DATA_RUN = re.compile(r"[\w$+/=]{200,}")

# str.splitlines() also breaks on these; an editor counts them as text.
_NOT_LINE_BREAKS = re.compile("[\v\f\x1c-\x1e\x85\u2028\u2029]")

# `form.reset(` is not a call of the page's own reset(), but the JS parser
# reports both as "reset". The name gets a suffix before parsing so the two can
# be told apart after it. `window.reset(` is the page's own function, and in
# `...rows(` the dots are a spread.
_MEMBER_CALL = re.compile(
    r"(?P<keep>@[\w$.]*|(?<![\w$.])(?:window|globalThis|self)\s*)?"
    r"(?P<dot>(?<!\.)\.\s*)(?P<name>[A-Za-z_$][\w$]*)(?=\s*(?:\?\.\s*)?\()"
)
_MEMBER_SUFFIX = "__cbm_member__"

# What export_html has written since v1.0: its title, then the graph data.
_EXPORT_TITLE = "<title>Codebase Map — "
_EXPORT_DATA = '\nconst DATA = {"project": '


def is_codebase_map_export(path: Path) -> bool:
    """True for an HTML map written by ``codebase-map generate``."""
    if path.suffix.lower() not in HTML_EXTENSIONS:
        return False
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return _EXPORT_TITLE in source and _EXPORT_DATA in source


class HtmlParser(TypeScriptParser):
    """TS/JS parser that also reads the scripts written inside HTML pages."""

    def supported_extensions(self) -> list[str]:
        return [*super().supported_extensions(), *HTML_EXTENSIONS]

    def _parse_source(
        self, source: str, file_path: Path, base_module: str
    ) -> tuple[list[Node], list[Edge]]:
        if file_path.suffix.lower() not in HTML_EXTENSIONS:
            return super()._parse_source(source, file_path, base_module)

        # Scripts are parsed one by one: an unclosed brace or comment ends with
        # its own script, as it does in a browser.
        nodes: list[Node] = []
        edges: list[Edge] = []
        for line, body in _inline_scripts(source):
            padded = "\n" * (line - 1) + _prepare(body)
            found = super()._parse_source(padded, file_path, base_module)
            nodes.extend(found[0])
            edges.extend(found[1])
        return nodes, self._link_page_calls(nodes, edges)

    def _link_page_calls(self, nodes: list[Node], edges: list[Edge]) -> list[Edge]:
        """Point calls at the page's own functions, across its scripts.

        Other targets (``fetch``, ``getElementById``) keep their bare name, as
        in ``.js`` files.
        """
        own = {node.name: node.id for node in nodes if not node.parent_class}
        linked: list[Edge] = []
        for edge in edges:
            if edge.edge_type is not EdgeType.IMPORTS:
                name = edge.target.removesuffix(_MEMBER_SUFFIX)
                if name == edge.target:
                    edge.target = own.get(name, name)
                elif name in own:
                    continue  # form.reset() while the page has a reset() too
                else:
                    edge.target = name
            linked.append(edge)
        return linked

    def _module_id(self, file_path: Path, base_module: str) -> str:
        """Keep the extension, so index.html and index.js do not share ids."""
        module = super()._module_id(file_path, base_module)
        suffix = file_path.suffix.lower()
        return module + suffix if suffix in HTML_EXTENSIONS else module

    def _infer_layer(self, file_path: Path) -> LayerType:
        """A page's functions are UI code, like the .tsx/.jsx fallback."""
        layer = super()._infer_layer(file_path)
        is_page = file_path.suffix.lower() in HTML_EXTENSIONS
        return LayerType.UTIL if is_page and layer is LayerType.UNKNOWN else layer


class _ScriptCollector(HTMLParser):
    """Collect (first line, text) of every inline JavaScript element."""

    def __init__(self) -> None:
        super().__init__()
        self.scripts: list[tuple[int, str]] = []
        self._line = 0  # 0: not inside a script that is wanted
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "script":
            return
        values = dict(attrs)
        kind = (values.get("type") or "").split(";")[0].strip().lower()
        if "src" not in values and kind in _JS_TYPES:
            # the text starts on the line where the tag ends
            tag_text = self.get_starttag_text() or ""
            self._line = self.getpos()[0] + tag_text.count("\n")
            self._text = []

    def handle_data(self, data: str) -> None:
        if self._line:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._line:
            self.scripts.append((self._line, "".join(self._text)))
            self._line = 0


def _inline_scripts(source: str) -> list[tuple[int, str]]:
    collector = _ScriptCollector()
    collector.feed(source)
    collector.close()
    return collector.scripts


def _prepare(body: str) -> str:
    """Script text for the JS parser, with the same number of lines."""
    lines = ["" if _is_minified(line) else line for line in body.split("\n")]
    text = _NOT_LINE_BREAKS.sub(" ", "\n".join(lines))
    text = _DATA_RUN.sub("_", text)
    return _MEMBER_CALL.sub(_mark_member, text)


def _is_minified(line: str) -> bool:
    if len(line) < _MINIFIED_LENGTH:
        return False
    return len(_FUNCTION_SYNTAX.findall(line)) * _MINIFIED_DENSITY >= len(line)


def _mark_member(match: re.Match[str]) -> str:
    # `.catch(` stays as it is: the JS parser drops it as a keyword
    if match["keep"] or match["name"] in _CALL_BLOCKLIST:
        return match[0]
    return match[0] + _MEMBER_SUFFIX
