# HC-AI | ticket: FDD-TOOL-CODEMAP
"""JavaScript inside HTML pages (``language: html``).

Each inline ``<script>`` of an ``.html`` / ``.htm`` file is handed to the TS/JS
parser on its own, padded with blank lines so that every line number is the
one in the HTML file.

Skipped: scripts with ``src`` (browsers ignore their inline text), scripts
whose type is not JavaScript (JSON, templates, import maps), scripts inside
HTML comments, and minified libraries. Pages exported by Codebase Map itself
are left out by the builder (``is_codebase_map_export``).
"""

from __future__ import annotations

import re
import zlib
from itertools import groupby
from pathlib import Path

from codebase_map.fingerprint import text_hash
from codebase_map.graph.models import Edge, EdgeType, LayerType, Node
from codebase_map.parsers.typescript_parser import _CALL_BLOCKLIST, TypeScriptParser

# The builder matches extensions case-sensitively; Windows tools write .HTM
HTML_EXTENSIONS = (".html", ".htm", ".HTML", ".HTM")

# The page is scanned tag by tag, as a browser does, so that a "<script>" or a
# "<!--" inside an attribute, a comment or a <textarea> is not taken for markup.
# Not html.parser: its result differs between Python patch releases.
_MARKUP = re.compile(r"<!--|<(?P<tag>[A-Za-z][^\s/>]*)")
_COMMENT = re.compile(r"<!--(?:-?>|.*?(?:--!?>|\Z))", re.DOTALL)
_ATTRIBUTE = re.compile(
    r"[\s/]*(?P<name>[^\s/>=]+)"
    r"(?:\s*=\s*(?:\"(?P<dq>[^\"]*)\"|'(?P<sq>[^']*)'|(?P<bare>[^\s>]+)))?"
)
_TAG_END = re.compile(r"[\s/=]*(?:>|\Z)")
# Elements whose content is text up to their end tag
_TEXT_END = {
    tag: re.compile(rf"</{tag}(?=[\s/>])|\Z", re.IGNORECASE)
    for tag in ("script", "style", "textarea", "title")
}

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

# A minified library: neighbouring long lines, together this large and with code
# written without spaces (`){`, `}var`, `n=>n`) at least this often. Libraries
# have it every 30-60 characters. A single long line is kept however dense it
# is: people and AI write a table row's template that way.
_LONG_LINE = 400
_LIBRARY_SIZE = 5000
_LIBRARY_DENSITY = 100
_MINIFIED_SYNTAX = re.compile(
    r"\)\{|[^\s]=>[^\s]|[;{})](?:return|var|let|const|function|if|for|throw|this)\b"
)

# What makes the JS parser slow on a page that embeds its data. Unbroken runs
# (base64, hex) become a checksum, so a change in them still changes the
# function's fingerprint. Every "//" costs a scan to the end of the line; a line
# with more of them than this is a list of addresses, not code with a comment.
# A ruler (`//////// Section`) is one long run of slashes and stays a comment.
_DATA_RUN = re.compile(r"[\w$][\w$+/=]{99,}")
_ADDRESS_SLASHES = re.compile(r"(?<!/)/{2,3}(?!/)")
_MAX_ADDRESSES = 20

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
        libraries: list[int] = []
        for first_line, body in _inline_scripts(source):
            lines = body.split("\n")
            for start, end in _library_ranges(lines):
                libraries.append(first_line + start)
                lines[start:end] = [_checksum("\n".join(lines[start:end]))] + [""] * (
                    end - start - 1
                )
            padded = "\n" * (first_line - 1) + _prepare("\n".join(lines))
            found = super()._parse_source(padded, file_path, base_module)
            nodes.extend(found[0])
            edges.extend(found[1])
        if libraries:
            where = ", ".join(map(str, libraries))
            print(f"[WARN] {file_path}: skipped minified library at line {where}")
        self._combine_same_name(nodes)
        return nodes, edges

    def non_runtime_ranges(self, lines: list[str]) -> list[tuple[int, int]]:
        """Imports of the page's scripts; its markup counts as runtime code.

        Markup carries behaviour (``onclick``, form fields), so a change in it
        is reported as a change outside functions.
        """
        ranges: list[tuple[int, int]] = []
        for first_line, body in _inline_scripts("\n".join(lines)):
            script = _prepare(body).split("\n")
            for start, end in super().non_runtime_ranges(script):
                ranges.append((first_line + start - 1, first_line + end - 1))
        return ranges

    @staticmethod
    def _combine_same_name(nodes: list[Node]) -> None:
        """Two scripts may declare the same name; an edit to either one shows.

        The graph keeps one node per id. The TS/JS parser combines fingerprints
        the same way within one script.
        """
        hashes: dict[str, list[str]] = {}
        for node in nodes:
            hashes.setdefault(node.id, []).append(node.metadata["body_hash"])
        for node in nodes:
            if len(hashes[node.id]) > 1:
                node.metadata["body_hash"] = text_hash(" ".join(hashes[node.id]))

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
                elif name in own and "receiver" not in edge.metadata:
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
    line, counted = 1, 0
    position = 0
    while markup := _MARKUP.search(source, position):
        if markup["tag"] is None:
            position = _COMMENT.match(source, markup.start()).end()
            continue
        attrs, position = _read_attributes(source, markup.end())
        tag = markup["tag"].lower()
        # <title/> is an empty element in an inline SVG
        if tag not in _TEXT_END or (tag == "title" and source[position - 2] == "/"):
            continue
        end = _TEXT_END[tag].search(source, position).start()
        kind = attrs.get("type", "").split(";")[0].strip().lower()
        if tag == "script" and "src" not in attrs and kind in _JS_TYPES:
            line += source.count("\n", counted, position)
            counted = position
            scripts.append((line, source[position:end]))
        position = end
    return scripts


def _read_attributes(source: str, position: int) -> tuple[dict[str, str], int]:
    """Attributes of the tag whose name ends at ``position``, and where it ends."""
    attrs: dict[str, str] = {}
    while not (end := _TAG_END.match(source, position)):
        attr = _ATTRIBUTE.match(source, position)
        if attr is None:  # a stray "="
            position += 1
            continue
        value = attr["dq"] or attr["sq"] or attr["bare"] or ""
        attrs.setdefault(attr["name"].lower(), value)
        position = attr.end()
    return attrs, end.end()


def has_page_scripts(path: Path) -> bool:
    """True for a page with inline JavaScript that is not an exported map."""
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return bool(_inline_scripts(source)) and not is_codebase_map_export(path)


def _library_ranges(lines: list[str]) -> list[tuple[int, int]]:
    """0-based ``[start, end)`` ranges of lines that hold a minified library."""
    ranges: list[tuple[int, int]] = []
    start = 0
    for is_long, group in groupby(lines, key=lambda line: len(line) >= _LONG_LINE):
        block = list(group)
        end = start + len(block)
        if is_long:
            size = sum(map(len, block))
            syntax = sum(len(_MINIFIED_SYNTAX.findall(line)) for line in block)
            if size >= _LIBRARY_SIZE and syntax * _LIBRARY_DENSITY >= size:
                ranges.append((start, end))
        start = end
    return ranges


def _checksum(text: str) -> str:
    return f"_{zlib.crc32(text.encode('utf-8', 'replace')):x}"


def _prepare(text: str) -> str:
    """Script text for the JS parser, with the same number of lines."""
    text = _NOT_LINE_BREAKS.sub(" ", text)
    text = _DATA_RUN.sub(lambda run: _checksum(run[0]), text)
    if text.count("//") > _MAX_ADDRESSES:
        text = "\n".join(map(_blank_addresses, text.split("\n")))
    return _MEMBER_CALL.sub(_mark_member, text)


def _blank_addresses(line: str) -> str:
    if line.count("//") <= _MAX_ADDRESSES or line.lstrip().startswith("//"):
        return line
    return _ADDRESS_SLASHES.sub("  ", line)


def _mark_member(match: re.Match[str]) -> str:
    # `.catch(` stays as it is: the JS parser drops it as a keyword
    if match["keep"] or match["name"] in _CALL_BLOCKLIST:
        return match[0]
    return match[0] + _MEMBER_SUFFIX
