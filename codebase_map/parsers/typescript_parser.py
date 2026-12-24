# HC-AI | ticket: FDD-TOOL-CODEMAP
"""TypeScript / JavaScript Parser (CM-S3-06).

Regex-based line parser for .ts/.tsx/.js/.jsx files. Extracts:
  - Function declarations (function foo, const foo = () => ...)
  - Functions written as a value (const foo = function () {}, window.foo = ...)
    and the methods of an object (const App = { init() {} } → App.init)
  - Class declarations and methods
  - Decorators (@Controller, @Get, @Post → ROUTE)
  - Imports (import ... from './module'), including multi-line ones
  - Call expressions and JSX element usage (best-effort, body scan)
  - Where each function ends, and a content fingerprint of its body

Design note: chosen over tree-sitter WASM to keep zero-deps + offline.
The regex approach targets common, well-formatted TS/JS patterns and
should hit ≥95% function/class capture for typical NestJS/Express/Next.js
codebases. Edge cases (deeply nested arrow chains, computed prop names)
are tolerated by skip-not-crash.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from pathlib import Path
from typing import Iterator, NamedTuple

from codebase_map.fingerprint import named_hashes
from codebase_map.graph.models import Edge, EdgeType, LayerType, Node, NodeType
from codebase_map.parsers.base import BaseParser, decode_source

# HC-AI | ticket: FDD-TOOL-CODEMAP
# Reuse FDD comment annotation regex for parity with python_parser
_FDD_PATTERN = re.compile(
    r"//[^\n]*?(?:FDD|ticket)\s*:\s*(FDD-[A-Z]+-[A-Z0-9]+)", re.IGNORECASE
)

# function foo(...)  /  export function foo<T>(...)  /  export default function foo
# VIBE-102: an optional generic parameter list may sit between the name and "(".
_FUNC_DECL = re.compile(
    r"^\s*(?:export\s+(?P<default>default\s+)?)?(?:async\s+)?function\s*\*?\s*"
    r"(?P<name>[A-Za-z_$][\w$]*)\s*(?:<.*?>)?\s*\("
)

# const foo = (...) => ...  /  export const foo = async <T>(...): R =>
_ARROW_CONST = re.compile(
    r"^\s*(?:export\s+)?(?:const|let|var)\s+(?P<name>[A-Za-z_$][\w$]*)\s*"
    r"(?::\s*[^=]+)?=\s*(?:async\s+)?(?:<[^>(]*>\s*)?"
    r"(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*(?::\s*[^=]+?)?\s*=>"
)

# VIBE-102: `const foo = (` — the parameter list continues on the next lines,
# as formatters write it for a component with several props.
_ARROW_OPEN = re.compile(
    r"^\s*(?:export\s+)?(?:const|let|var)\s+(?P<name>[A-Za-z_$][\w$]*)\s*"
    r"(?::\s*[^=]+)?=\s*(?:async\s+)?(?:<[^>(]*>\s*)?\("
)
# What follows the ")" that closes an arrow function's parameter list
_ARROW_TAIL = re.compile(r"\s*(?::\s*[^=]+?)?\s*=>")

# class Foo  /  export class Foo  /  export default class Foo extends Bar
_CLASS_DECL = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?)?(?:abstract\s+)?class\s+"
    r"(?P<name>[A-Za-z_$][\w$]*)"
    r"(?:\s+extends\s+(?P<base>[A-Za-z_$][\w$.]*))?"
)

# Method inside class body: foo(...) {   /   async foo(...) {   /   private foo(...) :
_METHOD_DECL = re.compile(
    r"^\s*(?:public\s+|private\s+|protected\s+|static\s+|readonly\s+|async\s+)*"
    r"(?P<name>[A-Za-z_$][\w$]*)\s*\(.*\)\s*(?::\s*[^={]+)?\s*\{"
)

# Decorators: @Controller(...)  @Get('/path')  @Post()
_DECORATOR = re.compile(r"^\s*@(?P<name>[A-Za-z_$][\w$.]*)")

# VIBE-102: whole import statements, which may span several lines.
#   import { Foo, Bar as Baz } from './x'  /  import Default from "x"  /  import "x"
_IMPORT_STMT = re.compile(
    r"^[ \t]*import\s+(?P<type>type\s+)?(?P<clause>[^;'\"]*?)\s*from\s*"
    r"['\"](?P<src>[^'\"]+)['\"]"
    r"|^[ \t]*import\s*['\"](?P<bare>[^'\"]+)['\"]",
    re.MULTILINE,
)
_IMPORT_LINE = re.compile(r"^\s*import\b")
# VIBE-103: `export { a, b as c } from "./x"` and `export * from "./x"`
_REEXPORT_STMT = re.compile(
    r"^[ \t]*export\s+(?P<type>type\s+)?"
    r"(?P<clause>\*(?:\s+as\s+[A-Za-z_$][\w$]*)?|\{[^}]*\})\s*from\s*"
    r"['\"](?P<src>[^'\"]+)['\"]",
    re.MULTILINE,
)
# STACK-102: `export { a, b }`, `module.exports = { a, b }`, `exports.x = a`
_EXPORT_LIST = re.compile(
    r"^[ \t]*(?:export\s*|module\.exports\s*=\s*)(?P<list>\{[^{}]*\})"
    r"|^[ \t]*(?:module\.)?exports(?P<key>\.[\w$]+)?\s*=\s*(?P<one>[\w$]+)\s*;?\s*$",
    re.MULTILINE,
)
# STACK-102: `this[name]()` can call any method of the class
_CALL_BY_NAME = re.compile(r"\bthis\[(?![\"'] *[\"']\])[^\]\n]+\]\s*(?:\?\.)?\(")
# The same for an object: `this[name]`, `Object.values(this)`, `const self = this`.
# `this.save` names the method, and `.bind(this)` gives nothing away.
_THIS_AS_VALUE = re.compile(r"(?<!\bbind\()\bthis\b(?!\s*\??\.\s*[A-Za-z_$])")
_EXPORTED_VARIABLE = re.compile(
    r"^[ \t]*export\s+(?:const|let|var)\s+(?P<name>[A-Za-z_$][\w$]*)", re.MULTILINE
)
_VARIABLE_KEYWORD = re.compile(r"\b(?:const|let|var)\s+$")
# STACK-102: what makes a file a module; without it its functions are global
_MODULE_SYNTAX = re.compile(
    r"^[ \t]*(?:import|export)\b|\bexports\b|\brequire\(|\bdefine\(", re.MULTILINE
)
# VIBE-103: a top-level declaration that exists only for the type checker
_TYPE_DECL = re.compile(
    r"^(?:export\s+)?(?:declare\s+\S|type\s+[A-Za-z_$]|interface\s+[A-Za-z_$])"
)
_TYPE_CONTINUES_AFTER = ("=", "|", "&", ",", "<", "?", ":", "extends")
_TYPE_CONTINUES_BEFORE = ("|", "&", "?", ":", "extends")
_IDENTIFIER = re.compile(r"[A-Za-z_$][\w$]*")
_EXPORT_DEFAULT_NAME = re.compile(
    r"^\s*export\s+default\s+(?P<name>[A-Za-z_$][\w$]*)\s*;?\s*$"
)

# Call expression — best effort: name( OR obj.name(
# Type arguments and an optional-call dot may sit between the name and "(":
# getJson<Booking[]>(url), track?.("made")
# The receiver is "App" in App.save(), window.App.save() and ...App.rows().
_CALL = re.compile(
    r"(?:(?:(?<![\w$.])|(?<=\.\.\.))(?:(?:window|globalThis)\s*\??\.\s*)?"
    r"(?P<receiver>[A-Za-z_$][\w$]*)\s*\??\.\s*)?"
    r"(?P<name>[A-Za-z_$][\w$]*)\s*"
    r"(?:<[^<>()=;]*(?:<[^<>()=;]*>[^<>()=;]*)*>\s*)?(?:\?\.)?\("
)

# VIBE-102: JSX element that uses a component, e.g. <BookingForm ... />.
# The look-behind keeps generic type arguments such as Array<Slot> out.
# The name may be the last thing on its line, with the props on the next ones.
_JSX_TAG = re.compile(r"(?<![\w.)\]])<(?P<name>[A-Z][\w$]*)(?=[\s/>]|$)")

# `export default memo(Chart)` — the default export is a wrapped function
_EXPORT_DEFAULT_WRAPPED = re.compile(
    r"^\s*export\s+default\s+[\w$.]+\s*\(\s*(?P<name>[A-Za-z_$][\w$]*)\s*[,)]"
)

# CommonJS: const x = require("./x")  /  const { a, b: c } = require("./x")
_REQUIRE_STMT = re.compile(
    r"^[ \t]*(?:const|let|var)\s+(?P<clause>\{[^}]*\}|[A-Za-z_$][\w$]*)\s*=\s*"
    r"require\(\s*['\"](?P<src>[^'\"]+)['\"]\s*\)",
    re.MULTILINE,
)
# import("./x") and any other require("./x"): a dependency without names
_DYNAMIC_IMPORT = re.compile(
    r"\b(?:import|require)\(\s*['\"](?P<src>[^'\"]+)['\"]\s*\)"
)

# A column-0 line that starts something that runs; a type declaration whose
# end was not found must not run past it.
_RUNTIME_START = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:const|let|var|function|class|import|if|for|while|return)\b"
)
_REGEX_MAY_FOLLOW = set("(,=:[!&|?{};+-*%~^")
_REGEX_KEYWORDS = ("return", "typeof", "case", "throw", "await", "yield", "void")

# End of a function signature on the declaration line: ") {" or "): Type {"
_SIGNATURE_END = re.compile(r"\)\s*(?::\s*[^={]+)?\s*\{")

# A line ending with one of these continues on the next line.
_CONTINUATION_ENDINGS = ("=>", "(", "[", "{", ",", "+", "-", "*", "/", "&", "|", "?")
_CONTINUATION_ENDINGS += (":", "=", ".")
# A line starting with one of these continues the previous line.
_CONTINUATION_STARTS = (".", "?", ":", "+", "-", "*", "/", "%", "&", "|", "^", "=", ",")

# Tokens that look like calls but are control flow / not real function calls
_CALL_BLOCKLIST = {
    "if",
    "for",
    "while",
    "switch",
    "return",
    "catch",
    "function",
    "typeof",
    "new",
    "await",
    "throw",
    "yield",
    "class",
    "super",
    "constructor",
    "import",
    "export",
    "Number",
    "String",
    "Boolean",
    "Array",
    "Object",
    "Map",
    "Set",
    "Promise",
}

# Decorators that mark routes (NestJS / common HTTP frameworks)
_ROUTE_DECORATORS = {
    "Controller",
    "Get",
    "Post",
    "Put",
    "Patch",
    "Delete",
    "Options",
    "Head",
    "All",
    "Route",
    "RestController",
}

# HC-AI | ticket: FDD-TOOL-CODEMAP
# Functions written as a value. These patterns run on the code-only view of the
# whole file, so a value may start on the line after its name.
#   const f = <value>  /  window.f = <value>  /  (window as any).f = <value>
_NAME = r"[A-Za-z_$][\w$]*"
_ASSIGNMENT = re.compile(
    r"^[ \t]*(?P<target>(?:export\s+)?(?:const|let|var)\s+"
    r"|(?P<window>(?:window|globalThis|\(\s*(?:window|globalThis)\s+as\s[^()=]+\))"
    rf"\s*\.\s*))(?P<name>{_NAME})\s*(?::(?:=>|[^=\n])+)?=(?![=>])\s*",
    re.MULTILINE,
)
# async function* name<T>(
_FUNCTION_VALUE = re.compile(
    rf"(?:async\s+)?function\b\s*\*?\s*(?:{_NAME})?\s*(?:<[^()]*>\s*)?\("
)
# async <T>(  /  async x =>
_ARROW_VALUE = re.compile(
    rf"(?:async\b\s*)?(?:(?:<[^()]*>\s*)?(?P<params>\()|{_NAME}\s*=>)"
)
# In an object: `name: <value>` and `async *name(`, `get name(`
_PROPERTY = re.compile(rf"(?P<name>{_NAME})\s*:\s*")
_SHORT_METHOD = re.compile(
    r"(?:async\b\s*)?\*?\s*(?:(?:get|(?P<setter>set))\s+)?"
    rf"(?P<name>{_NAME})\s*(?:<[^()]*>\s*)?\("
)
# `function () { ... }()` and `function f() {}.name` are not functions;
# `function () { ... }.bind(this)` is one
_INVOKED = re.compile(r"\s*(?:\(|\.(?!\s*bind\b))")
_SPACE = re.compile(r"\s*")
_BRACKET = re.compile(r"[(){}\[\],;\n]")
_OPENING_BRACKET = {")": "(", "]": "[", "}": "{"}
# A "{" after one of these belongs to a return type, not to the function body
_TYPE_BEFORE_BRACE = (":", "|", "&", "<", ",", "(", "[", "=>")

# A multi-line signature that has not opened its body after this many lines is
# treated as a declaration without a body.
_MAX_SIGNATURE_LINES = 60


class _CodeLines:
    """Read a file line by line and tell code from strings and comments.

    Structure — where a comment starts, which braces open a block — must be
    read from code alone: the `//` of a URL inside a template literal is not a
    comment, and a "{" inside a string does not open anything. ``clean``
    returns two views of a line, both the same length as each other:

    * ``code``: comments removed, the contents of every string, template
      literal and regular expression replaced by spaces;
    * ``calls``: the same, except that template literals keep their text, so
      a call inside ``${...}`` is still seen.

    Template literals and block comments may span lines; that state is kept
    between calls.
    """

    def __init__(self) -> None:
        self.in_block_comment = False
        self.in_template = False

    def clean(self, line: str) -> tuple[str, str]:
        code: list[str] = []
        calls: list[str] = []
        length = len(line)
        index = 0
        quote = ""

        def emit(char: str, keep_for_calls: bool = False) -> None:
            code.append(" ")
            calls.append(char if keep_for_calls else " ")

        while index < length:
            char = line[index]
            if self.in_block_comment:
                end = line.find("*/", index)
                stop = length if end < 0 else end + 2
                for _ in range(index, stop):
                    emit(" ")
                self.in_block_comment = end < 0
                index = stop
            elif self.in_template:
                if char == "\\" and index + 1 < length:
                    emit(char, True)
                    emit(line[index + 1], True)
                    index += 2
                    continue
                if char == "`":
                    self.in_template = False
                    code.append(char)
                    calls.append(char)
                else:
                    emit(char, True)
                index += 1
            elif quote:
                if char == "\\" and index + 1 < length:
                    emit(" ")
                    emit(" ")
                    index += 2
                    continue
                if char == quote:
                    quote = ""
                    code.append(char)
                    calls.append(char)
                else:
                    emit(" ")
                index += 1
            elif char == "/" and line.startswith("//", index):
                break  # the rest of the line is a comment
            elif char == "/" and line.startswith("/*", index):
                self.in_block_comment = True
            elif char == "/" and self._regex_starts(code, line, index):
                end = self._regex_end(line, index)
                code.append("/")
                calls.append("/")
                for _ in range(index + 1, end):
                    emit(" ")
                code.append("/")
                calls.append("/")
                index = end + 1
            elif char in "\"'" and line.find(char, index + 1) > 0:
                # an apostrophe in JSX text has no closing quote on its line
                quote = char
                code.append(char)
                calls.append(char)
                index += 1
            elif char == "`":
                self.in_template = True
                code.append(char)
                calls.append(char)
                index += 1
            else:
                code.append(char)
                calls.append(char)
                index += 1
        return "".join(code), "".join(calls)

    @staticmethod
    def _regex_starts(code: list[str], line: str, index: int) -> bool:
        """True when the "/" at ``index`` opens a regular expression literal."""
        if line.startswith("/>", index):
            return False  # the end of a JSX tag
        before = "".join(code).rstrip()
        if before and before[-1] not in _REGEX_MAY_FOLLOW:
            if not before.endswith(_REGEX_KEYWORDS):
                return False
        return _CodeLines._regex_end(line, index) > index

    @staticmethod
    def _regex_end(line: str, index: int) -> int:
        """Index of the "/" that closes the literal opened at ``index``, or -1."""
        position = index + 1
        in_class = False
        while position < len(line):
            char = line[position]
            if char == "\\":
                position += 2
                continue
            if char == "[":
                in_class = True
            elif char == "]":
                in_class = False
            elif char == "/" and not in_class:
                return position
            position += 1
        return -1


class _FunctionValue(NamedTuple):
    """A function written as a value; positions are offsets in the file's code."""

    name: str
    owner: str  # "App" for a method of `const App = { ... }`, else ""
    on_window: bool
    start: int
    body: int  # after the "(" of the parameters, or after the arrow of `x => ...`
    end: int
    setter: bool = False


class _Segment(NamedTuple):
    """A line of the file, or a part of one that holds a function value."""

    line_number: int
    code: str
    calls: str
    offset: int
    value: _FunctionValue | None  # the function that starts here


# HC-AI | ticket: FDD-TOOL-CODEMAP
def _function_values(code: str) -> list[_FunctionValue]:
    """Every function assigned to a variable or `window`, and object methods.

    `const f = () => ...` is not listed: the line rules of the parser find it.
    """
    values: list[_FunctionValue] = []
    for match in _ASSIGNMENT.finditer(code):
        name = match["name"]
        on_window = match["window"] is not None
        if code.startswith("{", match.end()):
            for method in _object_methods(code, name, match.end()):
                values.append(method._replace(on_window=on_window))
            continue
        if not on_window and not _FUNCTION_VALUE.match(code, match.end()):
            continue
        span = _function_span(code, match.end(), in_object=False)
        if span:
            start = match.start("target")
            values.append(_FunctionValue(name, "", on_window, start, *span))
    return sorted(values, key=lambda value: value.start)


def _object_methods(code: str, owner: str, opening: int) -> Iterator[_FunctionValue]:
    """The functions that are direct properties of the object at ``opening``.

    Functions inside a property's own object or in the arguments of a call
    (`save: debounce(() => ...)`) are not methods of ``owner``.
    """
    position = opening
    while position < len(code) and code[position] in "{,":
        start = position = _skip_space(code, position + 1)
        prop = _PROPERTY.match(code, start)
        method = None if prop else _SHORT_METHOD.match(code, start)
        span: tuple[int, int] | None = None
        if prop:
            span = _function_span(code, prop.end(), in_object=True)
        elif method:
            end = _block_end(code, method.end())
            span = (method.end(), end) if end > 0 else None
        found = prop or method
        if found and span:
            setter = method is not None and method["setter"] is not None
            yield _FunctionValue(found["name"], owner, False, start, *span, setter)
            position = span[1]
        position = _closing(code, position, ",")


def _function_span(code: str, start: int, in_object: bool) -> tuple[int, int] | None:
    """(body, end) of the function that is the whole value at ``start``."""
    head = _FUNCTION_VALUE.match(code, start)
    if head:
        end = _block_end(code, head.end())
        if end < 0 or _INVOKED.match(code, end):
            return None
        return head.end(), end
    head = _ARROW_VALUE.match(code, start)
    if not head:
        return None
    arrow = head.end()
    if head["params"]:
        tail = _ARROW_TAIL.match(code, _closing(code, head.end()) + 1)
        if not tail:
            return None
        arrow = tail.end()
    first = _skip_space(code, arrow)
    if code.startswith("{", first):
        end = _closing(code, first + 1) + 1
    elif in_object:
        end = _closing(code, first, ",")
    else:
        end = _statement_end(code, first)
    while end > arrow and code[end - 1 : end].isspace():
        end -= 1
    return head.end(), min(end, len(code))


def _block_end(code: str, params: int) -> int:
    """Where the body ends of the function whose parameters start at ``params``.

    -1 when no body follows the parameters, as in a call.
    """
    position = _skip_space(code, _closing(code, params) + 1)
    if not code.startswith(("{", ":"), position):
        return -1
    while True:
        brace = code.find("{", position)
        if brace < 0:
            return -1
        end = min(_closing(code, brace + 1) + 1, len(code))
        if not code[position:brace].rstrip().endswith(_TYPE_BEFORE_BRACE):
            return end
        position = end


def _statement_end(code: str, start: int) -> int:
    """Where the expression statement at ``start`` ends, with or without a ";"."""
    end = _closing(code, start, ";\n")
    while code.startswith("\n", end):
        following = code.find("\n", end + 1)
        next_line = code[end + 1 : following if following > 0 else None]
        if TypeScriptParser._expression_ends(code[start:end], next_line.strip()):
            break
        end = _closing(code, end + 1, ";\n")
    return end


def _closing(code: str, start: int, stop_at: str = "") -> int:
    """Index of the bracket that closes the one ``start`` is inside of.

    A character of ``stop_at`` outside inner brackets ends the search too. The
    result is ``len(code)`` when nothing does.
    """
    inner: list[str] = []
    for match in _BRACKET.finditer(code, start):
        char = match[0]
        if char in "([{":
            inner.append(char)
        elif char in ")]}":
            if char == "}":
                # a lone "(" in JSX text ends with the block around it
                while inner and inner[-1] != "{":
                    inner.pop()
            if not inner:
                return match.start()
            if inner[-1] == _OPENING_BRACKET[char]:
                inner.pop()
        elif not inner and char in stop_at:
            return match.start()
    return len(code)


def _skip_space(code: str, start: int) -> int:
    match = _SPACE.match(code, start)
    return match.end() if match else start


def _segments(
    cleaned: list[tuple[str, str]], values: list[_FunctionValue]
) -> list[_Segment]:
    """The lines of a file, cut where a function value starts and ends.

    The parser reads the file segment by segment, so several methods written
    on one line are told apart like methods written on their own lines.
    """
    starts = {value.start: value for value in values}
    cuts = sorted({at for v in values for at in (v.start, v.body, v.end)})
    segments: list[_Segment] = []
    offset = 0
    for number, (code, calls) in enumerate(cleaned, start=1):
        first = bisect_left(cuts, offset + 1)
        last = bisect_left(cuts, offset + len(code))
        columns = [0, *(cut - offset for cut in cuts[first:last]), len(code)]
        for left, right in zip(columns, columns[1:]):
            part = _Segment(
                number,
                code[left:right],
                calls[left:right],
                offset + left,
                starts.get(offset + left),
            )
            if len(columns) == 2 or part.code.strip() or part.calls.strip():
                segments.append(part)
        offset += len(code) + 1
    return segments


class _OpenFunction:
    """A function whose end has not been seen yet."""

    __slots__ = (
        "node",
        "depth_before",
        "opened",
        "expression",
        "balance",
        "parens",
        "last_segment",
    )

    def __init__(
        self,
        node: Node,
        depth_before: int,
        opened: bool,
        expression: bool,
        last_segment: int | None = None,
    ) -> None:
        self.node = node
        self.depth_before = depth_before
        self.opened = opened  # the block body's "{" has been seen
        self.expression = expression  # arrow function with an expression body
        # index of the segment it ends on, when that is known in advance
        self.last_segment = last_segment
        self.balance = 0  # open "(" and "[" of an expression body
        self.parens = 0  # open "(" of a signature whose body has not opened


class TypeScriptParser(BaseParser):
    """Regex-based TS/JS parser. Extends BaseParser interface."""

    # What a subclass appends to the name of a method call before parsing
    member_suffix = ""

    def supported_extensions(self) -> list[str]:
        return [".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts"]

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # VIBE-103: hooks for file-level dependencies and the runtime module hash
    def module_id(self, rel_path: Path, base_module: str = "") -> str:
        return self._module_id(rel_path, base_module)

    def non_runtime_ranges(self, lines: list[str]) -> list[tuple[int, int]]:
        """Imports, re-exports and type-only declarations at the top level."""
        cleaner = _CodeLines()
        code = [cleaner.clean(raw)[0] for raw in lines]
        source = "\n".join(lines)
        ranges: list[tuple[int, int]] = []
        for pattern in (_IMPORT_STMT, _REEXPORT_STMT):
            for match in pattern.finditer(source):
                first = source.count("\n", 0, match.start())
                last = source.count("\n", 0, match.end())
                # a statement quoted in a comment or a string is not an import
                if code[first].lstrip().startswith(("import", "export")):
                    ranges.append((first + 1, last + 1))
        index = 0
        while index < len(code):
            if _TYPE_DECL.match(code[index]):
                end = self._type_declaration_end(code, index)
                ranges.append((index + 1, end + 1))
                index = end + 1
            else:
                index += 1
        return ranges

    @staticmethod
    def _type_declaration_end(code: list[str], start: int) -> int:
        """Index of the last line of the type declaration starting at ``start``.

        ``code`` is the code-only view of the file, so brackets inside strings
        and comments do not count.
        """
        balance = 0
        for index in range(start, len(code)):
            text = code[index].strip()
            if index > start and _RUNTIME_START.match(code[index]):
                return index - 1
            balance += sum(text.count(char) for char in "{([")
            balance -= sum(text.count(char) for char in "})]")
            if balance > 0:
                continue
            if text.endswith(";"):
                return index
            following = code[index + 1].strip() if index + 1 < len(code) else ""
            if text.endswith(_TYPE_CONTINUES_AFTER):
                continue
            if following.startswith(_TYPE_CONTINUES_BEFORE):
                continue
            return index
        return len(code) - 1

    # ─────────────────────────────────────────────────────────────────
    # Public API
    # ─────────────────────────────────────────────────────────────────
    def parse_file(
        self, file_path: Path, base_module: str = "", rel_path: Path | None = None
    ) -> tuple[list[Node], list[Edge]]:
        self.failure = ""
        try:
            source = decode_source(file_path.read_bytes())
        except (OSError, UnicodeDecodeError) as exc:
            self.failure = "unreadable"
            print(f"[WARN] TS parser: cannot read {file_path}: {exc}")
            return [], []

        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # VIBE-102: ids, layer and domain come from the project-relative path
        # when the builder supplies one, so they are the same on every machine.
        id_path = rel_path if rel_path is not None else file_path
        try:
            nodes, edges = self._parse_source(source, id_path, base_module)
            return nodes, self._link_calls(nodes, edges)
        except Exception as exc:  # noqa: BLE001 — graceful skip per AC
            self.failure = "syntax_error"
            print(f"[WARN] TS parser: failed on {file_path}: {exc}")
            return [], []

    # ─────────────────────────────────────────────────────────────────
    # Core
    # ─────────────────────────────────────────────────────────────────
    def _parse_source(
        self, source: str, file_path: Path, base_module: str
    ) -> tuple[list[Node], list[Edge]]:
        nodes: list[Node] = []

        # Build module path: base_module + file stem (without ext)
        rel_module = self._module_id(file_path, base_module)
        domain = self._infer_domain(file_path, base_module)
        layer = self._infer_layer(file_path)

        lines = source.splitlines()
        fdd_by_line = self._extract_fdd(lines)
        cleaner = _CodeLines()
        cleaned = [cleaner.clean(raw) for raw in lines]
        code_lines = [code for code, _ in cleaned]
        importer = file_path.as_posix()
        edges: list[Edge] = self._import_edges(lines, code_lines, rel_module, importer)
        values = _function_values("\n".join(code_lines))
        segments = _segments(cleaned, values)
        segment_offsets = [segment.offset for segment in segments]
        line_offsets = [0]  # where each line starts in the file's code
        for text in code_lines:
            line_offsets.append(line_offsets[-1] + len(text) + 1)

        # State
        class_stack: list[tuple[Node, int]] = []  # [(class node, brace depth before)]
        open_funcs: list[_OpenFunction] = []  # innermost function last
        pending_decorators: list[str] = []
        default_names: set[str] = set()  # from `export default Name;`
        depth = 0  # global brace depth
        decorator_parens = 0  # open "(" of a decorator whose arguments span lines
        # `const name = (` seen, parameter list still open:
        # (name, line, brace depth before that line, open parentheses)
        pending_arrow: tuple[str, int, int, int] | None = None

        def new_node(name: str, ntype: NodeType, idx: int, parent: str = "") -> Node:
            owner = parent or rel_module
            node = self._make_node(
                nid=f"{owner}.{name}",
                name=name,
                ntype=ntype,
                layer=layer,
                domain=domain,
                file_path=str(file_path),
                line_start=idx,
                decorators=pending_decorators[:],
                fdd=self._find_fdd(fdd_by_line, idx),
                parent_class=parent,
            )
            node.metadata["module"] = rel_module
            nodes.append(node)
            # a decorator is a function that runs with the thing it decorates
            for decorator in node.decorators:
                edges.append(
                    Edge(
                        source=node.id,
                        target=decorator.split(".")[0],
                        edge_type=EdgeType.CALLS,
                        metadata={"via": "decorator"},
                    )
                )
            pending_decorators.clear()
            return node

        def link_to_outer_function(fnode: Node) -> None:
            """A function declared inside another one is part of it: link them,
            so a change in a nested handler reaches the component."""
            if open_funcs and open_funcs[-1].node.id != fnode.id:
                outer = open_funcs[-1].node
                fnode.metadata["nested_in"] = outer.id
                edges.append(
                    Edge(
                        source=outer.id,
                        target=fnode.id,
                        edge_type=EdgeType.CALLS,
                        metadata={"via": "nested"},
                    )
                )

        # HC-AI | ticket: FDD-TOOL-CODEMAP
        def declare_value(value: _FunctionValue, idx: int, depth_before: int) -> None:
            """Add a function value; its end is already known."""
            self._close_pending_siblings(open_funcs, depth_before, idx - 1)
            if value.owner:
                owner = f"{rel_module}.{value.owner}"
                fnode = new_node(value.name, NodeType.METHOD, idx, parent=owner)
            else:
                fnode = new_node(value.name, NodeType.FUNCTION, idx)
            if value.owner or value.on_window:
                fnode.metadata["object"] = value.owner or "window"
            if value.setter:
                fnode.metadata["setter"] = True
            if value.owner and value.on_window:  # `window.App = { ... }`
                fnode.metadata["object_shared"] = True
            link_to_outer_function(fnode)
            last = bisect_left(segment_offsets, value.end) - 1
            fnode.line_end = segments[last].line_number
            before = lines[idx - 1][: value.start - line_offsets[idx - 1]]
            after = lines[fnode.line_end - 1][
                value.end - line_offsets[fnode.line_end - 1] :
            ]
            if self._names_function(f"{before} {after}", value.name):
                fnode.metadata["named_beside"] = True
            open_funcs.append(_OpenFunction(fnode, depth_before, True, False, last))

        def declare_function(
            name: str,
            start: int,
            depth_before: int,
            depth_after: int,
            idx: int,
            line: str,
            tail: str,
            is_arrow: bool,
            next_text: str,
            call_tail: str,
        ) -> Node:
            """Add a function that starts on line ``start``.

            ``idx`` is the line where its signature ends and ``tail`` is the
            part of that line that already belongs to the body.
            """
            self._close_pending_siblings(open_funcs, depth_before, start - 1)
            fnode = new_node(name, self._classify_func(pending_decorators), start)
            link_to_outer_function(fnode)
            self._harvest_calls(call_tail, fnode.id, edges)
            self._open_function(
                open_funcs,
                fnode,
                depth_before,
                depth_after,
                idx,
                line,
                tail,
                is_arrow,
                next_text,
            )
            return fnode

        def harvest_outside_functions(text: str) -> None:
            """Calls in a class body belong to the class; the rest to the file."""
            if class_stack:
                self._harvest_calls(text, class_stack[-1][0].id, edges)
            else:
                self._harvest_calls(text, rel_module, edges, module_file=importer)

        for position, (idx, line, call_text, _, value) in enumerate(segments):
            # ``line`` is code only; ``call_text`` also keeps template literals
            delta = line.count("{") - line.count("}")
            following = segments[position + 1 : position + 2]
            next_text = following[0].code.strip() if following else ""
            self._close_ended_values(open_funcs, position)

            # `const f = function (`, `window.f = (` or a method in an object.
            # The segments that follow, up to its end, are its body.
            if value:
                pending_arrow = None
                declare_value(value, idx, depth)
                depth += delta
                continue

            # Arguments of a multi-line decorator, e.g. `@Component({ ... })`
            if decorator_parens > 0:
                decorator_parens += line.count("(") - line.count(")")
                harvest_outside_functions(call_text)
                depth += delta
                continue

            # Track decorators (apply to next decl)
            dec_match = _DECORATOR.match(line)
            if dec_match:
                pending_decorators.append(dec_match.group("name"))
                decorator_parens = max(line.count("(") - line.count(")"), 0)
                # calls in the decorator's arguments, e.g. @UseGuards(make())
                harvest_outside_functions(call_text[dec_match.end() :])
                depth += delta
                continue

            # Imports were collected from the whole source above
            if _IMPORT_LINE.match(line):
                depth += delta
                continue

            # The parameter list of `const name = (` may close on this line;
            # an arrow after it makes the declaration a function.
            if pending_arrow is not None:
                name, start, start_depth, parens = pending_arrow
                closing = self._closing_paren(line, parens)
                if closing < 0:
                    parens += line.count("(") - line.count(")")
                    waiting = idx - start < _MAX_SIGNATURE_LINES
                    pending_arrow = (
                        (name, start, start_depth, parens) if waiting else None
                    )
                else:
                    pending_arrow = None
                    rest = line[closing + 1 :]
                    tail_match = _ARROW_TAIL.match(rest)
                    if tail_match:
                        declare_function(
                            name,
                            start,
                            start_depth,
                            depth + delta,
                            idx,
                            line,
                            rest[tail_match.end() :],
                            True,
                            next_text,
                            call_text[closing + 1 + tail_match.end() :],
                        )
                        depth += delta
                        continue

            # Class declaration
            cls_match = _CLASS_DECL.match(line)
            if cls_match:
                self._close_pending_siblings(open_funcs, depth, idx - 1)
                cnode = new_node(
                    cls_match.group("name"),
                    self._classify_class(pending_decorators),
                    idx,
                )
                base = cls_match.group("base")
                if base:
                    cnode.metadata["bases"] = [base]
                    edges.append(
                        Edge(
                            source=cnode.id,
                            target=base,
                            edge_type=EdgeType.INHERITS,
                        )
                    )
                # Class body opens at next `{` — assume same line for simplicity
                if "{" in line:
                    if delta > 0:
                        class_stack.append((cnode, depth))
                    else:
                        cnode.line_end = idx
                    depth += delta
                continue

            # Function declaration
            fn_match = _FUNC_DECL.match(line)
            arrow_match = None if fn_match else _ARROW_CONST.match(line)
            decl_match = fn_match or arrow_match
            if decl_match:
                pending_arrow = None
                is_arrow = arrow_match is not None
                tail = self._body_tail(line, is_arrow)
                fnode = declare_function(
                    decl_match.group("name"),
                    idx,
                    depth,
                    depth + delta,
                    idx,
                    line,
                    tail,
                    is_arrow,
                    next_text,
                    call_text[len(line) - len(tail) :] if tail else "",
                )
                if fn_match and fn_match.group("default"):
                    fnode.metadata["export_default"] = True
                depth += delta
                continue

            # `const name = (` — wait for the end of the parameter list
            open_match = _ARROW_OPEN.match(line)
            if open_match:
                parens = line.count("(") - line.count(")")
                pending_arrow = None
                if parens > 0:
                    pending_arrow = (open_match.group("name"), idx, depth, parens)

            # Method inside class. Control-flow lines such as `if (x) {` also
            # match the method pattern; they are handled as ordinary lines.
            m_match = _METHOD_DECL.match(line) if class_stack else None
            mname = m_match.group("name") if m_match else ""
            if m_match and (mname not in _CALL_BLOCKLIST or mname == "constructor"):
                cls_node, _ = class_stack[-1]
                is_route = any(d in _ROUTE_DECORATORS for d in pending_decorators)
                mnode = new_node(
                    mname,
                    NodeType.ROUTE if is_route else NodeType.METHOD,
                    idx,
                    parent=cls_node.id,
                )
                tail = self._body_tail(line, is_arrow=False)
                if tail:
                    self._harvest_calls(
                        call_text[len(line) - len(tail) :], mnode.id, edges
                    )
                if delta > 0:
                    open_funcs.append(_OpenFunction(mnode, depth, True, False))
                else:
                    mnode.line_end = idx
                depth += delta
                self._close_finished(
                    open_funcs, class_stack, depth, idx, line, next_text
                )
                continue

            # `export default Name;` or `export default memo(Name);` marks an
            # already-declared function
            default_match = _EXPORT_DEFAULT_NAME.match(
                line
            ) or _EXPORT_DEFAULT_WRAPPED.match(line)
            if default_match:
                default_names.add(default_match.group("name"))

            # Calls belong to the innermost open function. Outside every
            # function they are still dependencies: of the class whose body
            # this is, or of the file (inline handlers, initialisers).
            if open_funcs:
                self._harvest_calls(call_text, open_funcs[-1].node.id, edges)
            else:
                harvest_outside_functions(call_text)

            # Brace tracking, then close whatever ended on this line
            depth += delta
            self._close_finished(open_funcs, class_stack, depth, idx, line, next_text)

            # Reset stale decorators (orphan decorator with no decl)
            if line.strip() and not _DECORATOR.match(line):
                pending_decorators.clear()

        # Anything still open runs to the end of the file; a signature whose
        # body never opened has no body.
        for open_func in open_funcs:
            if open_func.last_segment is not None:
                continue
            has_body = open_func.opened or open_func.expression
            open_func.node.line_end = len(lines) if has_body else 0
        for cls_node, _ in class_stack:
            cls_node.line_end = len(lines)

        for node in nodes:
            node.line_end = node.line_end or node.line_start
            if node.name in default_names and not node.parent_class:
                node.metadata["export_default"] = True
        self._mark_exported(nodes, code_lines)
        self._mark_objects(nodes, [calls for _, calls in cleaned], default_names)
        hashes = named_hashes(lines, [(n.id, n.line_start, n.line_end) for n in nodes])
        for node in nodes:
            node.metadata["body_hash"] = hashes[node.id]

        return nodes, edges

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def _link_calls(self, nodes: list[Node], edges: list[Edge]) -> list[Edge]:
        """Point `App.save()` and `this.save()` at the methods of the object App.

        Only objects of the same file are known here. Any other method call
        keeps the bare name of the method.
        """
        by_id = {node.id: node for node in nodes}
        owners = {
            node.metadata["object"]: node.parent_class
            for node in nodes
            if "object" in node.metadata and node.parent_class
        }

        def object_around(node: Node | None) -> str:
            seen: set[str] = set()
            while node and node.id not in seen:
                if "object" in node.metadata:
                    return node.parent_class
                seen.add(node.id)
                node = by_id.get(node.metadata.get("nested_in", ""))
            return ""

        for edge in edges:
            receiver = edge.metadata.pop("receiver", "")
            if not receiver or not owners:
                continue
            if receiver == "this":
                owner = object_around(by_id.get(edge.source))
            else:
                owner = owners.get(receiver, "")
            method = f"{owner}.{edge.target.removesuffix(self.member_suffix)}"
            if owner and method in by_id:
                edge.target = method
        return edges

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # STACK-102: an exported function can be used by something outside the
    # files CBM reads (a framework, a URL), so the graph records which ones are.
    @staticmethod
    def _mark_exported(nodes: list[Node], code_lines: list[str]) -> None:
        """Set ``metadata["exported"]`` on what the file exports by name.

        A plain script exports nothing and shares everything: a page, or the host
        that runs it, reaches its functions by name. They count as exported.
        `module.exports = name` is the default export of a CommonJS file.
        """
        code = "\n".join(code_lines)
        is_script = not _MODULE_SYNTAX.search(code)
        listed: set[str] = set()
        whole = ""
        for match in _EXPORT_LIST.finditer(code):
            text = match.group("list") or match.group("one")
            listed.update(_IDENTIFIER.findall(text))
            if match.group("one") and not match.group("key"):
                whole = text
        for node in nodes:
            if node.parent_class or "nested_in" in node.metadata:
                continue
            if node.node_type is not NodeType.FUNCTION and _CALL_BY_NAME.search(
                "\n".join(code_lines[node.line_start - 1 : node.line_end])
            ):
                node.metadata["calls_by_name"] = True
            if node.name == whole:
                node.metadata["export_default"] = "module.exports"
            if (
                is_script
                or node.name in listed
                or "export_default" in node.metadata
                or code_lines[node.line_start - 1].lstrip().startswith("export")
            ):
                node.metadata["exported"] = True

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def _mark_objects(
        self, nodes: list[Node], call_lines: list[str], exported: set[str]
    ) -> None:
        """Set ``metadata["object_shared"]`` on methods of an object used whole.

        `register(App)`, `export { App }` and `Object.values(this)` give every
        method to code that never says its name. Only `App.save` does. As in
        ``_mark_exported``, a plain script shares all it has.
        """
        methods: dict[str, list[Node]] = {}
        setters: set[str] = set()
        for node in nodes:
            if "setter" in node.metadata:
                setters.add(node.id)
            if "object" in node.metadata and node.parent_class:
                methods.setdefault(node.metadata["object"], []).append(node)
        if not methods:
            return
        code = "\n".join(call_lines)
        if self.member_suffix:
            code = code.replace(self.member_suffix, "")
            call_lines = code.split("\n")
        shared = {match["name"] for match in _EXPORTED_VARIABLE.finditer(code)}
        shared |= exported
        for match in _EXPORT_LIST.finditer(code):
            shared.update(_IDENTIFIER.findall(match["list"] or match["one"]))
        names = "|".join(map(re.escape, methods))
        for match in re.finditer(
            rf"(?:(?<![\w$.])|(?<=\.\.\.))(?P<name>{names})(?![\w$])"
            r"(?!\s*\??\.\s*[A-Za-z_$])",
            code,
        ):
            before = code[max(0, match.start() - 16) : match.start()]
            if not _VARIABLE_KEYWORD.search(before):
                shared.add(match["name"])
        is_script = not _MODULE_SYNTAX.search(code)
        for name, held in methods.items():
            is_shared = (
                is_script
                or name in shared
                or any(
                    _THIS_AS_VALUE.search(
                        "\n".join(call_lines[node.line_start - 1 : node.line_end])
                    )
                    for node in held
                )
            )
            for node in held:
                if is_shared:
                    node.metadata["object_shared"] = True
                if node.id in setters:  # a getter of the same name has the same id
                    node.metadata["setter"] = True

    def _names_function(self, text: str, name: str) -> bool:
        """True when ``text``, the rest of a function's line, has its name too."""
        if self.member_suffix:
            text = text.replace(self.member_suffix, "")
        return bool(re.search(rf"(?<![\w$]){re.escape(name)}(?![\w$])", text))

    # ─────────────────────────────────────────────────────────────────
    # Scope tracking (VIBE-102)
    # ─────────────────────────────────────────────────────────────────
    @staticmethod
    def _close_ended_values(open_funcs: list[_OpenFunction], position: int) -> None:
        """Pop the function values that ended before segment ``position``."""
        for index, open_func in enumerate(open_funcs):
            last = open_func.last_segment
            if last is not None and last < position:
                for inner in open_funcs[index + 1 :]:
                    inner.node.line_end = inner.node.line_end or open_func.node.line_end
                del open_funcs[index:]
                return

    def _open_function(
        self,
        open_funcs: list[_OpenFunction],
        node: Node,
        depth_before: int,
        depth_after: int,
        idx: int,
        line: str,
        tail: str,
        is_arrow: bool,
        next_text: str,
    ) -> None:
        """Record a freshly declared function, or finish it if it ends on ``idx``."""
        stripped = line.rstrip()
        if depth_after > depth_before:
            open_funcs.append(_OpenFunction(node, depth_before, True, False))
        elif stripped.endswith(";") or ("{" in line and stripped.endswith("}")):
            node.line_end = idx
        elif is_arrow:
            balance = self._bracket_balance(tail)
            if tail.strip() and balance <= 0 and self._expression_ends(tail, next_text):
                node.line_end = idx
                return
            open_func = _OpenFunction(node, depth_before, False, True)
            open_func.balance = balance
            open_funcs.append(open_func)
        else:
            # Signature continues on the following lines
            open_func = _OpenFunction(node, depth_before, False, False)
            open_func.parens = line.count("(") - line.count(")")
            open_funcs.append(open_func)

    def _close_finished(
        self,
        open_funcs: list[_OpenFunction],
        class_stack: list[tuple[Node, int]],
        depth: int,
        idx: int,
        line: str,
        next_text: str,
    ) -> None:
        """Pop every function and class whose body ended on line ``idx``."""
        stripped = line.strip()
        while open_funcs:
            top = open_funcs[-1]
            if top.last_segment is not None:
                break  # _close_ended_values closes it
            if top.expression:
                top.balance += self._bracket_balance(line)
                if depth < top.depth_before:
                    # The block around the arrow closed: it ended the line before
                    top.node.line_end = max(idx - 1, top.node.line_start)
                elif depth > top.depth_before or top.balance > 0:
                    break
                elif not stripped:
                    top.node.line_end = max(idx - 1, top.node.line_start)
                elif self._expression_ends(stripped, next_text):
                    top.node.line_end = idx
                else:
                    break
            elif not top.opened:
                # Braces inside the parameter list are types, not the body
                top.parens += line.count("(") - line.count(")")
                if top.parens > 0:
                    break
                if depth > top.depth_before:
                    top.opened = True
                    break
                if stripped.endswith(";"):
                    top.node.line_end = idx  # a declaration without a body
                elif idx - top.node.line_start < _MAX_SIGNATURE_LINES:
                    break
                else:
                    top.node.line_end = top.node.line_start
            elif depth <= top.depth_before:
                top.node.line_end = idx
            else:
                break
            open_funcs.pop()

        while class_stack and depth <= class_stack[-1][1]:
            cls_node, _ = class_stack.pop()
            cls_node.line_end = idx

    def _close_pending_siblings(
        self, open_funcs: list[_OpenFunction], depth: int, last_line: int
    ) -> None:
        """A new declaration ends what was still pending at the same depth.

        That is an arrow function with an expression body (it ends on the line
        before), or a signature whose body never opened, such as an overload
        (it has no body, so it ends where it started).
        """
        while open_funcs and depth <= open_funcs[-1].depth_before:
            top = open_funcs[-1]
            if top.expression:
                top.node.line_end = max(last_line, top.node.line_start)
            elif not top.opened:
                top.node.line_end = top.node.line_start
            else:
                break
            open_funcs.pop()

    @staticmethod
    def _expression_ends(text: str, next_text: str) -> bool:
        """True when a bracket-balanced expression stops at the end of ``text``.

        ``next_text`` is the following line, stripped. Code written without
        semicolons relies on this: the expression goes on only if this line
        ends, or the next one starts, with an operator.
        """
        stripped = text.strip()
        if stripped.endswith(";"):
            return True
        if stripped.endswith(_CONTINUATION_ENDINGS):
            return False
        return not next_text.startswith(_CONTINUATION_STARTS)

    @staticmethod
    def _closing_paren(text: str, open_count: int) -> int:
        """Index of the ")" that closes ``open_count`` open ones, or -1."""
        for index, char in enumerate(text):
            if char == "(":
                open_count += 1
            elif char == ")":
                open_count -= 1
                if open_count == 0:
                    return index
        return -1

    @staticmethod
    def _bracket_balance(text: str) -> int:
        return text.count("(") + text.count("[") - text.count(")") - text.count("]")

    @staticmethod
    def _body_tail(line: str, is_arrow: bool) -> str:
        """Return the part of a declaration line that belongs to the body."""
        if is_arrow:
            return line.partition("=>")[2]
        match = _SIGNATURE_END.search(line)
        return line[match.end() :] if match else ""

    @staticmethod
    def _harvest_calls(
        text: str, caller_id: str, edges: list[Edge], module_file: str = ""
    ) -> None:
        """Add a CALLS edge for every call and JSX component found in ``text``.

        With ``module_file`` the call is made by the file's top-level code,
        which is no node: the edge is marked ``module_level`` and the builder
        turns it into a dependency of the file. ``receiver`` is what a method
        is called on; ``_link_calls`` uses it and takes it out again.
        """
        found: list[tuple[str, dict]] = []
        for call in _CALL.finditer(text):
            if call.group("name") not in _CALL_BLOCKLIST:
                receiver = call.group("receiver")
                metadata = {"receiver": receiver} if receiver else {}
                found.append((call.group("name"), metadata))
        for tag in _JSX_TAG.finditer(text):
            found.append((tag.group("name"), {"via": "jsx"}))
        for name, metadata in found:
            if module_file:
                metadata["module_level"] = module_file
            edges.append(
                Edge(
                    source=caller_id,
                    target=name,
                    edge_type=EdgeType.CALLS,
                    metadata=metadata,
                )
            )

    # ─────────────────────────────────────────────────────────────────
    # Imports (VIBE-102)
    # ─────────────────────────────────────────────────────────────────
    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # STACK-102: .vue, .svelte and .html files are not parsed, but what they
    # import tells which functions they use under another name.
    def imports_of(self, text: str, path: str) -> list[Edge]:
        """The IMPORTS edges of the scripts in a file this parser cannot read."""
        if "import" not in text and "require" not in text:
            return []
        lines = re.sub(r"(<script\b[^>]*>)", r"\1\n", text).split("\n")
        return self._import_edges(lines, lines, "", path)

    def _import_edges(
        self, lines: list[str], code_lines: list[str], rel_module: str, importer: str
    ) -> list[Edge]:
        """One IMPORTS edge per import, re-export or require.

        ``metadata["names"]`` maps each local name to the name it has in the
        imported module ("default" for a default import, "*" for a namespace),
        which lets the builder resolve calls to the function they refer to.
        ``metadata["file"]`` is the importing file. A statement that brings in
        types only is marked ``type_only``; a re-export is marked ``reexport``
        (and ``star`` for ``export * from``). ``code_lines`` is the code-only
        view, used to skip statements quoted in a comment or a string.
        """
        source = "\n".join(lines)
        edges: list[Edge] = []

        def starts_with(match: re.Match, words: tuple[str, ...]) -> bool:
            line = code_lines[source.count("\n", 0, match.start())]
            return line.lstrip().startswith(words)

        for match in _IMPORT_STMT.finditer(source):
            if not starts_with(match, ("import",)):
                continue
            src = match.group("src") or match.group("bare")
            edge = Edge(source=rel_module, target=src, edge_type=EdgeType.IMPORTS)
            edge.metadata["file"] = importer
            if match.group("bare"):
                edge.metadata["side_effect"] = True  # nothing is used by name
            if match.group("src"):
                names: dict[str, str] = {}
                if not match.group("type"):
                    names = self._import_names(match.group("clause") or "")
                if names:
                    edge.metadata["names"] = names
                else:
                    edge.metadata["type_only"] = True
            edges.append(edge)
        for match in _REEXPORT_STMT.finditer(source):
            if not starts_with(match, ("export",)):
                continue
            edge = Edge(
                source=rel_module,
                target=match.group("src"),
                edge_type=EdgeType.IMPORTS,
                metadata={"file": importer, "reexport": True},
            )
            clause = match.group("clause")
            if match.group("type"):
                edge.metadata["type_only"] = True
            elif clause.startswith("*"):
                if " as " not in clause:
                    edge.metadata["star"] = True
            else:
                names = self._import_names(clause)
                if names:
                    edge.metadata["names"] = names
                else:
                    edge.metadata["type_only"] = True
            edges.append(edge)

        # CommonJS and dynamic imports
        named_sources: set[str] = set()
        for match in _REQUIRE_STMT.finditer(source):
            if not starts_with(match, ("const", "let", "var")):
                continue
            names = self._require_names(match.group("clause"))
            named_sources.add(match.group("src"))
            edges.append(
                Edge(
                    source=rel_module,
                    target=match.group("src"),
                    edge_type=EdgeType.IMPORTS,
                    metadata={"file": importer, "names": names},
                )
            )
        for number, code in enumerate(code_lines):
            if "import(" not in code and "require(" not in code:
                continue
            for match in _DYNAMIC_IMPORT.finditer(lines[number]):
                if match.group("src") not in named_sources:
                    edges.append(
                        Edge(
                            source=rel_module,
                            target=match.group("src"),
                            edge_type=EdgeType.IMPORTS,
                            metadata={"file": importer},
                        )
                    )
        return edges

    @staticmethod
    def _require_names(clause: str) -> dict[str, str]:
        """`{ a, b: c }` or `x` on the left of a require → {local: exported}."""
        if not clause.startswith("{"):
            return {clause: "*"}
        names: dict[str, str] = {}
        for part in clause.strip("{}").split(","):
            exported, _, local = part.partition(":")
            exported, local = exported.strip(), local.strip()
            if exported:
                names[local or exported] = exported
        return names

    @staticmethod
    def _import_names(clause: str) -> dict[str, str]:
        """Parse `Default, { a, b as c }` into {local name: exported name}."""
        names: dict[str, str] = {}
        outside = clause
        braces = re.search(r"\{(.*?)\}", clause, re.DOTALL)
        if braces:
            outside = clause[: braces.start()] + clause[braces.end() :]
            for part in braces.group(1).split(","):
                part = part.strip()
                if not part or part.startswith("type "):
                    continue
                exported, _, local = part.partition(" as ")
                names[(local or exported).strip()] = exported.strip()
        for part in outside.split(","):
            part = part.strip()
            if part.startswith("*"):
                alias = part.partition(" as ")[2].strip()
                if alias:
                    names[alias] = "*"
            elif part and _IDENTIFIER.fullmatch(part):
                names[part] = "default"
        return names

    # ─────────────────────────────────────────────────────────────────
    # Helpers
    # ─────────────────────────────────────────────────────────────────
    def _make_node(
        self,
        nid: str,
        name: str,
        ntype: NodeType,
        layer: LayerType,
        domain: str,
        file_path: str,
        line_start: int,
        decorators: list[str],
        fdd: str,
        parent_class: str = "",
    ) -> Node:
        node = Node(
            id=nid,
            name=name,
            node_type=ntype,
            layer=layer,
            module_domain=domain,
            file_path=file_path,
            line_start=line_start,
            decorators=decorators,
            parent_class=parent_class,
        )
        if fdd:
            node.metadata["fdd"] = fdd
        node.metadata["language"] = "typescript"
        return node

    def _module_id(self, file_path: Path, base_module: str) -> str:
        stem = file_path.with_suffix("").as_posix()
        if base_module:
            return f"{base_module}.{stem.replace('/', '.')}"
        return stem.replace("/", ".")

    def _infer_domain(self, file_path: Path, base_module: str) -> str:
        parts = file_path.parts
        for known in (
            "crm",
            "cdp",
            "ecommerce",
            "auth",
            "billing",
            "private_traffic",
            "core",
        ):
            if known in parts:
                return known
        return base_module or "core"

    # HC-AI | ticket: CM-HOTFIX-V2.0.1 (POST-CM-S3-02)
    def _infer_layer(self, file_path: Path) -> LayerType:
        """Infer layer for a TS/JS file.

        POST-CM-S3-02: broadened to handle React frontend conventions so
        that typical page/component/hook files no longer fall through to
        UNKNOWN. HC baseline had 171/173 unknowns from React code — this
        maps them to the closest existing layer.
        """
        s = file_path.as_posix().lower()
        # VIBE-102: the rules below look for "/folder/". A project-relative
        # path gets a leading slash so a top-level folder matches as well.
        if not s.startswith("/"):
            s = f"/{s}"
        fname = s.rsplit("/", 1)[-1]

        # Tests first (most specific)
        if (
            "/test" in s
            or "/__tests__" in s
            or s.endswith(".test.ts")
            or s.endswith(".test.tsx")
            or s.endswith(".spec.ts")
            or s.endswith(".spec.tsx")
        ):
            return LayerType.TEST

        # Router: NestJS/Express controllers + React pages (UI routing)
        if (
            "controller" in fname
            or "/routes" in s
            or "/router" in s
            or "/pages/" in s
            or fname.endswith("page.tsx")
            or fname.endswith("page.jsx")
            or fname.endswith("page.ts")
            or fname.endswith("route.ts")
            or fname.endswith("route.tsx")
        ):
            return LayerType.ROUTER

        # Repository
        if "repository" in fname or "/repositories/" in s or "/repo/" in s:
            return LayerType.REPOSITORY

        # Schema — Zod / DTO / validation
        if (
            "schema" in fname
            or "/schemas/" in s
            or "/dto/" in s
            or fname.endswith(".dto.ts")
        ):
            return LayerType.SCHEMA

        # Model / entity — ORM layer
        if (
            "/models/" in s
            or "/entities/" in s
            or fname == "model.ts"
            or fname == "models.ts"
            or fname.endswith(".entity.ts")
            or fname.endswith(".model.ts")
        ):
            return LayerType.MODEL

        # Worker — background jobs / queues
        if (
            "/workers/" in s
            or "/jobs/" in s
            or "/queue" in s
            or fname.endswith(".worker.ts")
            or fname.endswith(".job.ts")
        ):
            return LayerType.WORKER

        # HC-AI | ticket: CM-HOTFIX-V2.0.1 (POLISH-01)
        # Service: business logic, API clients, state stores, hooks.
        # Explicit parentheses around the "useXxx" hook rule to keep
        # `and`/`or` precedence unambiguous (flagged in PR #38 review).
        if (
            "service" in fname
            or "/services/" in s
            or "/api/" in s
            or "/hooks/" in s
            or (
                fname.startswith("use")
                and (fname.endswith(".ts") or fname.endswith(".tsx"))
            )
            or "/store/" in s
            or "/stores/" in s
            or fname.endswith(".slice.ts")
            or fname.endswith(".client.ts")
            or fname == "client.ts"
        ):
            return LayerType.SERVICE

        # Util: shared UI components, helpers, modals, dialogs, utils
        if (
            "util" in s
            or "helper" in s
            or "/components/" in s
            or "/shared/" in s
            or "/widgets/" in s
            or "/common/" in s
            or fname.endswith("modal.tsx")
            or fname.endswith("dialog.tsx")
            or fname.endswith("drawer.tsx")
            or fname.endswith("dashboard.tsx")
        ):
            return LayerType.UTIL

        # Core
        if "/core/" in s or "/config" in s or "/constants" in s:
            return LayerType.CORE

        # Fallback: React .tsx/.jsx files → UTIL (UI component),
        # plain .ts/.js → SERVICE (business logic default).
        # Better than UNKNOWN; keeps graph actionable.
        if fname.endswith(".tsx") or fname.endswith(".jsx"):
            return LayerType.UTIL
        if fname.endswith(".ts") or fname.endswith(".js"):
            return LayerType.SERVICE

        return LayerType.UNKNOWN

    def _classify_func(self, decorators: list[str]) -> NodeType:
        if any(d in _ROUTE_DECORATORS for d in decorators):
            return NodeType.ROUTE
        return NodeType.FUNCTION

    def _classify_class(self, decorators: list[str]) -> NodeType:
        if any(d in _ROUTE_DECORATORS for d in decorators):
            return NodeType.ROUTE  # NestJS @Controller
        return NodeType.CLASS

    def _extract_fdd(self, lines: list[str]) -> dict[int, str]:
        result: dict[int, str] = {}
        for idx, line in enumerate(lines, start=1):
            m = _FDD_PATTERN.search(line)
            if m:
                result[idx] = m.group(1).upper()
        return result

    def _find_fdd(self, fdd_by_line: dict[int, str], line_start: int) -> str:
        for offset in range(0, 6):
            cand = fdd_by_line.get(line_start - offset)
            if cand:
                return cand
        return ""
