# HC-AI | ticket: FDD-TOOL-CODEMAP
"""JavaScript inside HTML pages (``language: html``).

Each inline ``<script>`` of an ``.html`` / ``.htm`` file is handed to the TS/JS
parser on its own, padded with blank lines so that every line number is the
one in the HTML file.

Skipped: scripts with ``src`` (browsers ignore their inline text), scripts
whose type is not JavaScript (JSON, templates, import maps), scripts inside
HTML comments, and the functions of a minified library. Pages exported by
Codebase Map itself are left out by the builder (``is_codebase_map_export``).
"""

from __future__ import annotations

import re
from pathlib import Path

from codebase_map.fingerprint import named_hashes
from codebase_map.graph.models import Edge, EdgeType, LayerType, Node
from codebase_map.parsers.typescript_parser import (
    _CALL_BLOCKLIST,
    ES_MODULE,
    TypeScriptParser,
)
from codebase_map.parsers.wrapped_values import one_of_each_id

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

# A minified library: long lines, together this large and with code written
# without spaces (`){`, `}var`, `n=>n`) at least this often; libraries have it
# every 30-60 characters. Nothing is cut out of the script, since a page may be
# written in the same style. The names a minifier gives, one or two characters
# long, get a suffix so that the library's own functions can be told apart.
_LONG_LINE = 300
_LIBRARY_SIZE = 5000
_LIBRARY_DENSITY = 100
_MINIFIED_SYNTAX = re.compile(
    r"\)\{|[^\s]=>[^\s]|[;{})](?:return|var|let|const|function|if|for|throw|this)\b"
)
_MINIFIED_NAME = re.compile(
    r"(?<![\w$.])(?P<name>[A-Za-z_$][\w$]?)(?=\(|=(?:\{|(?:async )?function\b))"
)
_MINIFIED_SUFFIX = "__cbm_minified__"

# What makes the JS parser slow on a page that embeds its data: unbroken runs
# (base64, hex), and every "//", which costs a scan to the end of the line. A
# line with more of them than this is a list of addresses, not code with a comment.
# In an address the slashes follow a character; a comment on that line stays.
_DATA_RUN = re.compile(r"[\w$][\w$+/=]{99,}")
_ADDRESS_SLASHES = re.compile(r"(?<=[\w:\"'`])/{2,3}(?!/)")
_MAX_ADDRESSES = 20

# str.splitlines() also breaks on these; an editor counts them as text.
_NOT_LINE_BREAKS = re.compile("[\v\f\x1c-\x1e\x85\u2028\u2029]")

# `form.reset(` is not a call of the page's own reset(), but the JS parser
# reports both as "reset". The name gets a suffix before parsing so the two can
# be told apart after it. `window.reset(` is the page's own function, and in
# `...rows(` the dots are a spread. The dot is on the same line as the name:
# otherwise the full stop of a `// comment.` would mark the line below it.
_MEMBER_CALL = re.compile(
    r"(?P<keep>@[\w$.]*|(?<![\w$.])(?:window|globalThis|self)\s*\??)?"
    r"(?<!\.)\.[ \t]*(?P<name>[A-Za-z_$][\w$]*)(?=\s*(?:\?\.\s*)?\()"
)
_MEMBER_SUFFIX = "__cbm_member__"

# HC-AI | ticket: FDD-TOOL-CODEMAP
# The names that a script may give to a function or an object
_MAY_DECLARE = re.compile(
    r"\b(?:function\b\s*\*?|(?:const|let|var)\s|(?:window|globalThis)\s*\.)\s*"
    r"([A-Za-z_$][\w$]*)"
)

# How the statements that non_runtime_ranges() looks for begin. Most page scripts
# have none and need no second pass, which takes seconds on a pasted library.
_NON_RUNTIME_LINE = re.compile(
    r"^[ \t]*(?:import|export|declare|type|interface)\b", re.MULTILINE
)

# What export_html has written since v1.0: its title, then the graph data.
_EXPORT_TITLE = "<title>Codebase Map — ".encode()
_EXPORT_DATA = b'\nconst DATA = {"project": '


def is_codebase_map_export(path: Path) -> bool:
    """True for an HTML map written by ``codebase-map generate``."""
    if path.suffix not in HTML_EXTENSIONS:
        return False
    try:
        return is_map_content(path.read_bytes())
    except OSError:
        return False


def is_map_content(raw: bytes) -> bool:
    """True for the content of such a map, or its first 2 MB."""
    return _EXPORT_TITLE in raw and _EXPORT_DATA in raw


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
        source = source.replace("\r\n", "\n").replace("\r", "\n")
        nodes: list[Node] = []
        edges: list[Edge] = []
        imported: list[Edge] = []  # calls of what the script itself imports
        minified: dict[str, int] = {}
        code, code_line = "", 1  # the page's scripts, each on its own lines
        # HC-AI | ticket: FDD-TOOL-CODEMAP
        scripts = _inline_scripts(source)
        self.page_names = frozenset(
            name for _, body in scripts for name in _MAY_DECLARE.findall(body)
        )
        parsed: list[tuple[list[Node], list[Edge]]] = []
        for first_line, body in scripts:
            code += "\n" * (first_line - code_line) + body
            code_line = first_line + body.count("\n")
            padded = "\n" * (first_line - 1) + _prepare(body)
            parsed.append(super()._parse_source(padded, file_path, base_module))
        one_of_each_id(parsed, lambda node_id: _MINIFIED_SUFFIX in node_id)
        self._one_of_each_id(parsed, file_path, base_module)
        for found in parsed:
            # HC-AI | ticket: FDD-TOOL-CODEMAP
            # In a library `a` is one of its own, also where it has no suffix
            if any(_MINIFIED_SUFFIX in node.id for node in found[0]):
                found[1][:] = [edge for edge in found[1] if not _is_short_value(edge)]
            for node in found[0]:
                if _MINIFIED_SUFFIX in node.id:
                    minified[node.id] = node.line_start
                else:
                    nodes.append(node)
            names = {
                name for edge in found[1] for name in edge.metadata.get("names", ())
            }
            for edge in found[1]:
                if "handed" in edge.metadata:
                    if edge.source not in minified:
                        edges.append(edge)
                    continue
                if edge.metadata.get("receiver") in names:
                    del edge.metadata["receiver"]  # an object of another file
                if edge.target in names:
                    edge.metadata.pop("bound", None)  # `window.save()`
                if edge.source not in minified:
                    (imported if edge.target in names else edges).append(edge)
        if any(edge.metadata.get("records") for edge in edges):
            edges.append(self.changes_in(split_page(source)[1]))
        if minified:
            where = ", ".join(map(str, sorted(set(minified.values()))))
            print(f"[WARN] {file_path}: skipped minified functions on line {where}")
        # Fingerprints of the script as written, not as prepared for the parser
        hashes = named_hashes(
            code.split("\n"), [(n.id, n.line_start, n.line_end or 0) for n in nodes]
        )
        for node in nodes:
            node.metadata["body_hash"] = hashes[node.id]
        # The builder follows imports to their file, before the page's functions
        return nodes, imported + self._link_page_calls(nodes, edges)

    def _one_of_each_id(
        self,
        parsed: list[tuple[list[Node], list[Edge]]],
        file_path: Path,
        base_module: str,
    ) -> None:
        """The rule of ``_one_of_each_name`` for functions of different scripts."""
        first = (False, -1)  # found by the line rules
        best: dict[str, tuple[bool, int]] = {}
        for nodes, _ in parsed:
            for node in nodes:
                rank = node.metadata.get("rank", first)
                best[node.id] = min(best.get(node.id, rank), rank)
        seen: set[str] = set()
        shares_name: set[str] = set()
        for nodes, _ in parsed:
            in_script = {n.id for n in nodes if n.metadata.get("rank") == best[n.id]}
            shares_name |= in_script & seen
            seen |= in_script
        for nodes, edges in parsed:
            others = {
                node.id: node.metadata.get("nested_in", "")
                for node in nodes
                if node.metadata.get("rank", first) > best[node.id]
            }
            if not others:
                continue
            shares_name.update(others)
            nodes[:] = [node for node in nodes if node.id not in others]
            for node in nodes:
                outer = node.metadata.get("nested_in")
                if outer in others:
                    del node.metadata["nested_in"]
                    if others[outer]:
                        node.metadata["nested_in"] = others[outer]
            for edge in list(edges):
                is_nesting = edge.metadata.get("via") == "nested"
                if is_nesting and (edge.target in others or edge.source in others):
                    edges.remove(edge)
                elif edge.source in others:
                    edge.source = others[edge.source]
                    if not edge.source:
                        edge.source = self._module_id(file_path, base_module)
                        edge.metadata["module_level"] = file_path.as_posix()
        for nodes, _ in parsed:
            for node in nodes:
                if node.id in shares_name:
                    node.metadata["shares_name"] = True

    def _is_plain_script(self, code: str) -> bool:
        """`require(` and `define(` do not make a module of a `<script>`."""
        return not ES_MODULE.search(code)

    def non_runtime_ranges(self, lines: list[str]) -> list[tuple[int, int]]:
        """Imports of the page's scripts; its markup counts as runtime code.

        Markup carries behaviour (``onclick``, form fields), so a change in it
        is reported as a change outside functions.
        """
        ranges: list[tuple[int, int]] = []
        for first_line, body in _inline_scripts("\n".join(lines)):
            if not _NON_RUNTIME_LINE.search(body):
                continue
            script = _prepare(body).split("\n")
            for start, end in super().non_runtime_ranges(script):
                ranges.append((first_line + start - 1, first_line + end - 1))
        return ranges

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def _link_calls(self, nodes: list[Node], edges: list[Edge]) -> list[Edge]:
        """``_parse_source`` linked them, with all scripts of the page at hand."""
        return edges

    def _link_page_calls(self, nodes: list[Node], edges: list[Edge]) -> list[Edge]:
        """Point calls at the page's own functions, across its scripts.

        Other targets (``fetch``, ``getElementById``) keep their bare name, as
        in ``.js`` files. Two kinds of call that share their name with a page
        function get no edge: a method call, because ``form.reset()`` is far
        more common than ``utils.reset()`` with ``utils = { reset }``, and a
        call made by a minified library's top-level code. Methods written in an
        object of the page (``App.reset()``) are linked first.
        """
        own = {node.name: node.id for node in nodes if not node.parent_class}
        wrapped = {node.id for node in nodes if "wrapped" in node.metadata}
        linked: list[Edge] = []
        for edge in super()._link_calls(nodes, edges):
            if edge.edge_type is not EdgeType.IMPORTS:
                name = edge.target.removesuffix(_MEMBER_SUFFIX)
                is_foreign = name != edge.target
                if name.endswith(_MINIFIED_SUFFIX):
                    name = name.removesuffix(_MINIFIED_SUFFIX)
                    is_foreign = "module_level" in edge.metadata
                if is_foreign and name in own:
                    continue
                target = own.get(name, name)
                # HC-AI | ticket: FDD-TOOL-CODEMAP
                # not for a parameter of that name, nor for the call in a wrapped
                # value that counts for the file as well: see the builder
                unsure = "hidden" in edge.metadata or "in_wrapped" in edge.metadata
                if unsure and target in wrapped:
                    target = name
                edge.target = name if is_foreign else target
            linked.append(edge)
        return linked

    def _module_id(self, file_path: Path, base_module: str) -> str:
        """Keep the extension, so index.html and index.js do not share ids."""
        return super()._module_id(file_path, base_module) + file_path.suffix

    def _infer_layer(self, file_path: Path) -> LayerType:
        """A page's functions are UI code, like the .tsx/.jsx fallback."""
        layer = super()._infer_layer(file_path)
        return LayerType.UTIL if layer is LayerType.UNKNOWN else layer


def _is_short_value(edge: Edge) -> bool:
    return "handed" in edge.metadata and len(edge.target) <= 2


def split_page(source: str) -> tuple[list[str], str]:
    """The text of every inline script, and the page without them.

    All keep the line numbers of the page.
    """
    scripts: list[str] = []
    markup = ""
    position = 0
    for start, end in _script_spans(source):
        scripts.append("\n" * source.count("\n", 0, start) + source[start:end])
        markup += source[position:start] + "\n" * source.count("\n", start, end)
        position = end
    return scripts, markup + source[position:]


def _inline_scripts(source: str) -> list[tuple[int, str]]:
    """(line in the page, text) of every inline JavaScript element."""
    return [
        (source.count("\n", 0, start) + 1, source[start:end])
        for start, end in _script_spans(source)
    ]


def _script_spans(source: str) -> list[tuple[int, int]]:
    """Where the text of every inline JavaScript element starts and ends."""
    spans: list[tuple[int, int]] = []
    position = 0
    while markup := _MARKUP.search(source, position):
        if markup["tag"] is None:
            position = _COMMENT.match(source, markup.start()).end()
            continue
        attrs, position = _read_attributes(source, markup.end())
        tag = markup["tag"].lower()
        if tag not in _TEXT_END:
            continue
        # <title/> and <style/> are empty elements in an inline SVG
        if tag in ("title", "style") and source[position - 2] == "/":
            continue
        end = _TEXT_END[tag].search(source, position).start()
        kind = attrs.get("type", "").split(";")[0].strip().lower()
        if tag == "script" and "src" not in attrs and kind in _JS_TYPES:
            spans.append((position, end))
        position = end
    return spans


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


def _prepare(text: str) -> str:
    """Script text for the JS parser, with the same number of lines."""
    text = _NOT_LINE_BREAKS.sub(" ", text)
    text = _DATA_RUN.sub(_shorten_data, text)
    lines = text.split("\n")
    if text.count("//") > _MAX_ADDRESSES:
        lines = [_blank_addresses(line) for line in lines]
    if _has_library(lines):
        lines = [
            (
                _MINIFIED_NAME.sub(_mark_minified, line)
                if len(line) >= _LONG_LINE
                else line
            )
            for line in lines
        ]
    return _MEMBER_CALL.sub(_mark_member, "\n".join(lines))


def _has_library(lines: list[str]) -> bool:
    """True when the script contains the code of a minified library."""
    long_lines = [line for line in lines if len(line) >= _LONG_LINE]
    size = sum(map(len, long_lines))
    if size < _LIBRARY_SIZE:
        return False
    syntax = sum(len(_MINIFIED_SYNTAX.findall(line)) for line in long_lines)
    return syntax * _LIBRARY_DENSITY >= size


def _shorten_data(run: re.Match[str]) -> str:
    # not data: `price+price+...+calc(`, and a ruler right after code, `x//=====`
    if run.string[run.end() : run.end() + 1] == "(" or "===" in run[0]:
        return run[0]
    return "_"


def _blank_addresses(line: str) -> str:
    if line.count("//") <= _MAX_ADDRESSES:
        return line
    return _ADDRESS_SLASHES.sub("  ", line)


def _mark_minified(match: re.Match[str]) -> str:
    # `if(` stays as it is: the JS parser knows it as a keyword
    if match["name"] in _CALL_BLOCKLIST:
        return match[0]
    return match[0] + _MINIFIED_SUFFIX


def _mark_member(match: re.Match[str]) -> str:
    # `.catch(` stays as it is: the JS parser drops it as a keyword
    if match["keep"] or match["name"] in _CALL_BLOCKLIST:
        return match[0]
    return match[0] + _MEMBER_SUFFIX
