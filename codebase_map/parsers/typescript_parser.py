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
from bisect import bisect_left, bisect_right
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterator, TypeVar

from codebase_map.fingerprint import named_hashes
from codebase_map.graph.models import Edge, EdgeType, LayerType, Node, NodeType
from codebase_map.parsers.base import BaseParser, decode_source
from codebase_map.parsers.function_values import (
    FunctionValue,
    ObjectValue,
    _Reader,
    expression_ends,
    function_values,
    object_values,
    segments,
)
from codebase_map.parsers.script_scopes import HIDDEN, Scopes
from codebase_map.parsers.script_values import values_in
from codebase_map.parsers.wrapped_values import (
    FoundIn,
    Wrapped,
    add_wrapped,
    put_in_note,
    share_calls,
    wrapped_values,
)

# HC-AI | ticket: FDD-TOOL-CODEMAP
# Reuse FDD comment annotation regex for parity with python_parser
# What stands after the "//" of a comment
_FDD_PATTERN = re.compile(r"(?:FDD|ticket)\s*:\s*(FDD-[A-Z]+-[A-Z0-9]+)", re.IGNORECASE)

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

# A line that may declare one of these, with the name it declares
_DECLARATION = re.compile(
    r"^[ \t]*(?:export\s+(?:default\s+)?)?(?:async\s+|abstract\s+)?"
    r"(?:(?:function\b\s*\*?|class\b|const\b|let\b|var\b)\s*)"
    r"(?P<name>[A-Za-z_$][\w$]*)[^\n]*",
    re.MULTILINE,
)

# Method inside class body: foo(...) {   /   async foo(...) {   /   private foo(...) :
_METHOD_DECL = re.compile(
    r"^\s*(?P<modifiers>"
    r"(?:public\s+|private\s+|protected\s+|static\s+|readonly\s+|async\s+)*)"
    r"(?P<name>[A-Za-z_$][\w$]*)\s*\(.*\)\s*(?::\s*[^={]+)?\s*\{"
)

# HC-AI | ticket: FDD-TOOL-CODEMAP
# A parameter with a decorator, a type or a default value, and a default value in
# `{...}` or `[...]`. Of the arguments of a call only an assignment looks like one.
_PARAMETER = re.compile(
    r"[(,]\s*(?:@|(?:\.\.\.)?(?:\w+\s+)*[\w$]+\??\s*(?::|=(?![=>])))"
)
_INNER_DEFAULT = re.compile(r"[{\[,:]\s*[\w$]+\s*=(?![=>])")

# Decorators: @Controller(...)  @Get('/path')  @Post()
_DECORATOR = re.compile(r"^\s*@(?P<name>[A-Za-z_$][\w$.]*)")

# VIBE-102: whole import statements, which may span several lines.
#   import { Foo, Bar as Baz } from './x'  /  import Default from "x"  /  import "x"
_IMPORT_STMT = re.compile(
    r"^[ \t]*import\s+(?P<type>type\s+)?(?:defer\s+(?=\*))?"
    r"(?P<clause>[^;'\"]*?)\s*from\s*"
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
# `this.save` names the method. Binding a method of the object, or a function
# written there, gives nothing away; `init.bind(this)` gives it all to init.
_THIS_AS_VALUE = re.compile(r"\bthis\b(?!\s*\??\.\s*[A-Za-z_$])")
_BOUND_TO_THIS = re.compile(r"(?:\bthis\s*\.\s*[\w$]+|\})\s*\.\s*bind\(\s*this\b")
_EXPORTED_VARIABLE = re.compile(
    r"^[ \t]*export\s+(?:const|let|var)\s+(?P<name>[A-Za-z_$][\w$]*)", re.MULTILINE
)
# HC-AI | ticket: FDD-TOOL-CODEMAP
# What a file exports where it declares it: that hides the same name of `export *`
_OWN_EXPORT = re.compile(
    r"^[ \t]*(?:@[\w$.]+(?:\([^()\n]*\))?\s*)*export\s+"
    r"(?:(?:declare|abstract|async)\s+)*"
    r"(?:(?P<variables>const\b(?!\s+enum\b)|let\b|var\b)"
    r"|(?:(?:const\s+)?enum|class|function\b\s*\*?|namespace|module|interface|type"
    r"|import)\s*(?P<name>[A-Za-z_$][\w$]*))",
    re.MULTILINE,
)
# `App` as in `register(App)` or `{ ...App }`, but not `App.save`
_VARIABLE_USED_WHOLE = re.compile(
    r"(?:(?<![\w$.])|(?<=\.\.\.))(?P<name>[A-Za-z_$][\w$]*)(?![\w$])"
    r"(?!\s*\??\.\s*[A-Za-z_$])"
)
# The same in the text of a file, where the words of a comment are names as well
_LOOKED_UP = re.compile(r"(?<![\w$.'\"/])(?P<name>[A-Za-z_$][\w$]*)(?:\?\.|!)?\[")
_BEFORE_NAME = re.compile(
    r"(?:[({\[,=:?&|!]|=>|\.\.\.|\b(?:return|await|yield|typeof|in|of|new|case)\b)"
    r"\s*(?P<name>[A-Za-z_$][\w$]*)"
)
_AFTER_NAME = re.compile(r"\s*(?:[)}\],;:?&|!=]|\Z|(?:as|in|instanceof)\b)|[ \t]*\n")
# HC-AI | ticket: FDD-TOOL-CODEMAP
# What a method is called on, when the call goes on after a line break
_RECEIVER = re.compile(
    r"(?:(?<![\w$.#])|(?<=\.\.\.))(?:(?:window|globalThis)\s*\??\.\s*)?"
    r"(?P<receiver>[A-Za-z_$][\w$]*)\s*\??\.\s*\Z"
)
_FROM_WINDOW = re.compile(r"(?<![\w$.])(?:window|globalThis)\s*\??\.\s*\Z")
# `api.save = other`, `api[name] = other`, `Object.assign(api, other)`, `api = other`
_PUT_IN = re.compile(
    r"(?<![\w$#])(?P<name>[A-Za-z_$][\w$]*)\s*"
    r"(?:\.\s*(?P<member>[A-Za-z_$][\w$]*)\s*|(?P<any>\[[^\]\n]*\])\s*)?"
    r"[-+*/%&|^?]{0,3}=(?![=>])"
)
# `const a: typeof api = x` and `type api = x` put nothing in `api`
_ONLY_A_TYPE = re.compile(r"(?::|\b(?:typeof|type)\s)\s*\Z")
_SPACES = re.compile(r"\s*")
_PUT_IN_MEMBER = re.compile(r"(?:\.\s*[A-Za-z_$][\w$]*|\])\s*[-+*/%&|^?]{0,3}=(?![=>])")
_FILLED = re.compile(
    # in a page `assign` has the suffix of a method call
    r"\bObject\s*\.\s*(?:assign|definePropert(?:y|ies)|setPrototypeOf)\w*\s*\(\s*"
    r"(?:(?:window|globalThis)\s*\.\s*)?(?P<name>[A-Za-z_$][\w$]*)"
    r"|\bdelete\s+(?:(?:window|globalThis)\s*\.\s*)?"
    r"(?P<deleted>[A-Za-z_$][\w$]*)\s*[.\[]"
)
# `export default api`, also with `as Api` or in `Object.freeze(api)`
_DEFAULT_OBJECT = re.compile(
    r"^[ \t]*export\s+default\s+(?:"
    r"(?P<name>[A-Za-z_$][\w$]*)\s*(?:(?:as|satisfies)\b[^;\n]*)?(?:;|$)"
    r"|Object\s*\.\s*(?:freeze|seal|preventExtensions)\(\s*"
    r"(?P<frozen>[A-Za-z_$][\w$]*)\s*\))",
    re.MULTILINE,
)
_LISTS = re.compile(r"export(?:s|\s*\{)")
_FROM_AHEAD = re.compile(r"\s*from\b")
_LIST_ENTRY = re.compile(
    r"(?P<name>[A-Za-z_$][\w$]*)(?:\s*(?P<how>:|\bas\b)\s*(?P<other>[A-Za-z_$][\w$]*))?"
)
# `module.exports.save = wrap(save)`, not `exports.save = save`
_EXPORTED_VALUE = re.compile(
    r"\bexports\s*\.\s*(?P<name>[\w$]+)\s*=(?!=)(?!\s*[\w$]+\s*;?\s*$)", re.MULTILINE
)
_FAR = 200  # how far before a call its receiver is looked for
WHOLE = "="  # the name under which `module.exports = api` is listed
_VARIABLE_KEYWORD = re.compile(r"\b(?:const|let|var)\s+$")
# STACK-102: what makes a file a module; without it its functions are global.
# `require(["x"], function () { ... })` loads AMD modules from a plain script, and
# `customElements.define()` has nothing to do with modules. A file that asks for
# `typeof module` or `typeof define` is made to run as a plain script as well.
# `export` and `import` can also be names of properties and methods.
ES_MODULE = re.compile(r"^[ \t]*(?:import|export)\b\s*[\w$*{\"'@]", re.MULTILINE)
_COMMON_JS = re.compile(
    r"(?<![\w$.])(?:(?:module\.)?exports\b(?!\s*[:(])|require\((?!\s*\[)|define\()"
)
_ALSO_A_SCRIPT = re.compile(r"\btypeof\s+(?:module|exports|require|define)\b")
# VIBE-103: a top-level declaration that exists only for the type checker
_TYPE_DECL = re.compile(
    r"^(?:export\s+)?(?:declare\s+\S|type\s+[A-Za-z_$]|interface\s+[A-Za-z_$])"
)
_TYPE_CONTINUES_AFTER = ("=", "|", "&", ",", "<", "?", ":", "extends")
_TYPE_CONTINUES_BEFORE = ("|", "&", "?", ":", "extends")
_IDENTIFIER = re.compile(r"[A-Za-z_$][\w$]*")
_WORD = re.compile(r"[\w$]+")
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
# HC-AI | ticket: FDD-TOOL-CODEMAP
# The text of a template literal up to what has a meaning in it, and the tokens of
# the code in its `${...}`
_IN_TEMPLATE_TEXT = re.compile(r"[`\\]|\$\{")
_TEMPLATE_TOKEN = re.compile(r"\s+|[\w$]+|//|/\*|=>|\+\+|--|.")
_STRING = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"")
_TAG_START = re.compile(r"</?[\w$.]*[\s/>]")
_REGEX = re.compile(r"/(?:[^/\\\[]|\\.|\[(?:[^\]\\]|\\.)*\])+/")
_REGEX_MAY_FOLLOW = set("(,=:[!&|?{};+-*%~^")
_REGEX_KEYWORDS = ("return", "typeof", "case", "throw", "await", "yield", "void")
_LONGEST_KEYWORD = max(map(len, _REGEX_KEYWORDS))
# HC-AI | ticket: FDD-TOOL-CODEMAP
# A "/" after one of these divides; after one of the keywords it does not
_VALUE_ENDS = (")", "]", "}", '"', "++", "--", "<", ">")
_BEFORE_CONDITION = ("if", "while", "for", "with")
_BEFORE_VALUE = {*_REGEX_KEYWORDS, "in", "of", "instanceof", "delete", "do", "else"}
# A line that holds more literals without an end than this is no code; looking for
# the end of each one would take time that grows with the square of its length
_MAX_UNCLOSED = 50

# End of a function signature on the declaration line: ") {" or "): Type {"
_SIGNATURE_END = re.compile(r"\)\s*(?::\s*[^={]+)?\s*\{")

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

# A multi-line signature that has not opened its body after this many lines is
# treated as a declaration without a body.
_MAX_SIGNATURE_LINES = 60

_Lines = TypeVar("_Lines", bound="_CodeLines")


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
    between calls. The code in a ``${...}`` can hold template literals of its own.
    """

    def __init__(self, nested: bool = True) -> None:
        self.in_block_comment = False
        self.nested = nested  # False: every "`" ends the open template literal
        # The open template literals, the innermost last. Each has the number of
        # "{" open in its `${...}`: 0 in the text of the literal.
        self.templates: list[int] = []
        # The last two tokens of the code in a `${...}`, and its open "(": True for
        # one that holds the condition of an `if` or a loop
        self._last = self._second_last = ""
        self._conditions: list[bool] = []
        self._unclosed = 0  # literals without an end on this line
        self._closing_tag = -1  # where the last "</" of this line is

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    @classmethod
    def clean_all(cls, lines: list[str]) -> list[tuple[str, str]]:
        """``clean`` for every line of a file."""
        return cls.read_all(lines)[1]

    @classmethod
    def read_all(
        cls: type[_Lines], lines: list[str]
    ) -> tuple[_Lines, list[tuple[str, str]]]:
        """The same, and what read them.

        A file that seems to end inside a template literal was misread somewhere,
        which hides all that follows. It is then read again by the simpler rule
        that every "`" ends the open literal.
        """
        cleaner = cls()
        cleaned = [cleaner.clean(line) for line in lines]
        if cleaner.templates:
            cleaner = cls(nested=False)
            cleaned = [cleaner.clean(line) for line in lines]
        return cleaner, cleaned

    def clean(self, line: str) -> tuple[str, str]:
        code: list[str] = []
        calls: list[str] = []
        length = len(line)
        index = 0
        quote = ""
        self._unclosed = 0
        self._closing_tag = line.rfind("</") if "`" in line or self.templates else -1

        def emit(char: str, keep_for_calls: bool = False) -> None:
            code.append(" ")
            calls.append(char if keep_for_calls else " ")

        while index < length:
            char = line[index]
            if self.in_block_comment:
                end = line.find("*/", index)
                stop = length if end < 0 else end + 2
                for position in range(index, stop):
                    # kept for ``read_templates``, which looks for each "`"
                    mark = bool(self.templates) and line[position] == "`"
                    emit(line[position], mark)
                self.in_block_comment = end < 0
                index = stop
            elif self.templates:
                stop = self._template_step(line, index)
                closed = not self.templates  # the "`" that ends the outermost one
                for position in range(index, stop):
                    emit(line[position], True)
                if closed:
                    code[-1] = char
                index = stop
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
            elif char == "/" and self._comment_starts(line, index):
                break  # the rest of the line is a comment
            elif char == "/" and line.startswith("/*", index):
                self.in_block_comment = True
            elif char == "/" and self._regex_starts(code, line, index):
                end = self._regex_end(line, index)
                # a "/" at the end of a line would read as a division that goes on
                code.append('"')
                calls.append("/")
                for _ in range(index + 1, end):
                    emit(" ")
                code.append('"')
                calls.append("/")
                index = end + 1
            elif char in "\"'" and line.find(char, index + 1) > 0:
                # an apostrophe in JSX text has no closing quote on its line
                quote = char
                code.append(char)
                calls.append(char)
                index += 1
            elif char == "`":
                self.templates.append(0)
                code.append(char)
                calls.append(char)
                index += 1
            else:
                code.append(char)
                calls.append(char)
                index += 1
        return "".join(code), "".join(calls)

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def _template_step(self, line: str, index: int) -> int:
        """Read one piece of a template literal; returns where the next starts."""
        if self.templates[-1]:
            return self._template_code_step(line, index)
        mark = _IN_TEMPLATE_TEXT.search(line, index)
        if mark is None:
            return len(line)
        if mark.start() > index:
            return mark.start()
        if mark.group() == "\\":
            return min(index + 2, len(line))
        if mark.group() == "`":
            self.templates.pop()
            self._remember('"')  # to the code around it a value, like a string
        elif self.nested:
            self.templates[-1] = 1
            self._remember("{")
        return mark.end()

    def _template_code_step(self, line: str, index: int) -> int:
        """The same for the code in a `${...}`."""
        match = _TEMPLATE_TOKEN.match(line, index)
        assert match is not None
        token, stop = match.group(), match.end()
        if token.isspace():
            return stop
        if token == "//" and not self._in_jsx_text(line, index):
            return len(line)  # a comment
        if token == "/*":
            self.in_block_comment = True
            return stop
        pattern = self._literal_at(token, line, index)
        if pattern and self._unclosed < _MAX_UNCLOSED:
            literal = pattern.match(line, index)
            if literal:
                token, stop = '"', literal.end()
            else:
                self._unclosed += 1
        if token == "`":
            self.templates.append(0)
        elif token == "{":
            self.templates[-1] += 1
        elif token == "}":
            self.templates[-1] -= 1
        elif token == "(":
            loop = self._last == "await" and self._second_last == "for"
            self._conditions.append(loop or self._last in _BEFORE_CONDITION)
        elif token == ")" and self._conditions and self._conditions.pop():
            token = ";"  # a statement follows
        self._remember(token)
        return stop

    def _in_jsx_text(self, line: str, index: int) -> bool:
        """True for the "//" of an address and of `<b>a // b</b>`."""
        if index > 1 and line[index - 1] == ":" and line[index - 2].isalpha():
            return True
        if index > self._closing_tag:
            return False
        end = line.rfind(">", 0, index)  # of the tag before the text
        start = line.rfind("<", 0, end) if end > 0 else -1
        return start >= 0 and _TAG_START.match(line, start) is not None

    def _literal_at(self, token: str, line: str, index: int) -> re.Pattern[str] | None:
        """The pattern of the string or regular expression that may start here."""
        if token in ("'", '"'):
            # the apostrophe of "don't" in the text of JSX starts no string
            in_word = index > 0 and _WORD.match(line[index - 1])
            return None if in_word and self._last not in _BEFORE_VALUE else _STRING
        return _REGEX if token == "/" and not self._after_value() else None

    def _remember(self, token: str) -> None:
        self._second_last, self._last = self._last, token

    def _after_value(self) -> bool:
        """True when the last token ends a value, so that a "/" divides it."""
        last, before = self._last, self._second_last
        if last == "!":  # `total! / 2`, but also `!/x/.test(y)`
            last, before = before, ""
        if _WORD.match(last):
            return last not in _BEFORE_VALUE or before == "."
        return last in _VALUE_ENDS

    @staticmethod
    def _comment_starts(line: str, index: int) -> bool:
        """False for the "//" of an address in JSX text, `<p>http://a.vn</p>`."""
        address = line.endswith(("http:", "https:"), 0, index)
        return line.startswith("//", index) and not address

    @staticmethod
    def _regex_starts(code: list[str], line: str, index: int) -> bool:
        """True when the "/" at ``index`` opens a regular expression literal."""
        if line.startswith("/>", index):
            return False  # the end of a JSX tag
        end = len(code)
        while end and code[end - 1].isspace():
            end -= 1
        # the last word is enough, and a minified line is long
        before = "".join(code[max(0, end - _LONGEST_KEYWORD) : end])
        if before and before[-1] not in _REGEX_MAY_FOLLOW:
            # not every ">": in JSX, `<p>/ text /</p>` is no regular expression
            if not before.endswith(("=>", *_REGEX_KEYWORDS)):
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


# HC-AI | ticket: FDD-TOOL-CODEMAP
def _used_whole(text: str) -> set[str]:
    """The names that ``text``, which can hold prose, seems to use as a value.

    `f(App)`, `<Form app={App} />`, `return App;` and `App[key]`, but not the
    App of "see App" or of "the App, which".
    """
    names = {match["name"] for match in _LOOKED_UP.finditer(text)}
    for match in _BEFORE_NAME.finditer(text):
        if _AFTER_NAME.match(text, match.end()):
            names.add(match["name"])
    return names


# HC-AI | ticket: FDD-TOOL-CODEMAP
def _receiver_before(calls: str, at: int) -> re.Match[str] | None:
    """`api` of `api.save` where ``at`` is the place of `save`, over any line break."""
    dot = at - 1
    while dot > 0 and calls[dot].isspace():
        dot -= 1
    if dot < 0 or calls[dot] != ".":
        return None
    return _RECEIVER.search(calls, max(dot - _FAR, 0), at)


def _take_out(record: dict[str, Any], member: str) -> None:
    """Forget what an object has as ``member``: "*" is all, "" the object itself."""
    for table in (record["ids"], record["names"]):
        if member in ("", "*"):
            table.clear()
        else:
            table.pop(member, None)


class _KnownObjects:
    """The objects of a file, or of all scripts of a page, and what they have."""

    def __init__(
        self, notes: list[dict[str, Any]], edges: list[Edge], nodes: dict[str, Node]
    ) -> None:
        self._notes = notes
        self._nodes = nodes
        self._shared: dict[str, list[dict[str, Any]]] = {}  # by their name
        self._of_method: dict[str, dict[str, Any]] = {}
        for record in (record for note in notes for record in note["records"]):
            if record["outside"]:
                self._shared.setdefault(record["name"], []).append(record)
            for node_id in record["ids"].values():
                self._of_method[node_id] = record
        for note in notes:
            for name in self._shared.keys() & note.get("puts", {}).keys():
                for put in note["puts"][name]:
                    self._change(note, name, *put)
        # `import { api }` of two scripts of a page can be two objects
        sources: dict[str, set[tuple[str, str]]] = {}
        for edge in edges:
            if "reexport" not in edge.metadata:
                for local, exported in edge.metadata.get("names", {}).items():
                    sources.setdefault(local, set()).add((edge.target, exported))
        self._clear = {local for local, found in sources.items() if len(found) == 1}

    def _change(
        self, note: dict[str, Any], name: str, member: str, at: int, is_global: bool
    ) -> None:
        """`App.save = other` in one script, for the object App of another one."""
        if not is_global and note["scopes"].variable(name, at) is not None:
            return
        for record in self._shared[name]:
            if any(record is own for own in note["records"]):
                continue
            if member or is_global or not record["is_constant"]:
                _take_out(record, member)

    def find(
        self, receiver: str, bound: Any, name: str, this: Node | None
    ) -> tuple[str, str] | None:
        """What ``receiver.name()`` runs, if that is clear.

        ("own", node id), or for the builder to look up: ("import", receiver) and
        ("listed", import), as in `import { stop } from "./a"; const api = { stop }`.
        """
        if bound == "import":
            return ("import", receiver) if receiver in self._clear else None
        found = [bound]
        if bound == "this":
            found = [self._of_method.get(this.id)] if this else []
        elif bound == "global":  # also of another script of the page
            found = self._shared.get(receiver, [])
        if len(found) != 1 or not found[0] or not found[0]["is_alone"]:
            return None
        target = found[0]["ids"].get(name, "")
        listed = found[0]["names"].get(name, "")
        if listed in self._clear:
            return "listed", listed
        if listed:  # a function of another script of the page
            node = next(iter(self._nodes.values()))
            target = f"{node.metadata['module']}.{listed}"
            if target in self._nodes and "nested_in" in self._nodes[target].metadata:
                return None
        return ("own", target) if target in self._nodes else None

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def name(self, kind: str, what: str) -> tuple[str, str] | None:
        """The same for a name that stands alone; ``_mark_values`` says what it is."""
        if kind == "import":
            return ("name", what) if what in self._clear else None
        if kind == "own":
            return kind, what
        for node in self._nodes.values():  # of a function in another script
            if node.name == what and not node.parent_class:
                return None if "nested_in" in node.metadata else ("own", node.id)
        return None

    def for_builder(
        self, calls: list[list[Any]], values: list[list[Any]], is_page: bool
    ) -> Edge | None:
        """An edge that has ``calls`` and what other files can reach here."""
        objects: dict[str, Any] = {}
        exports: dict[str, str] = {}
        changed: dict[str, list[str]] = {}
        own: list[str] = []
        for note in self._notes:
            for name, members in note["changed"].items():
                changed.setdefault(name, []).extend(members)
            if is_page:
                continue  # nothing can import from it
            for record in note["records"]:
                if record["on_window"] or not record["outside"]:
                    continue
                names = {k: v for k, v in record["names"].items() if v in self._clear}
                objects[record["name"]] = {"ids": record["ids"], "names": names}
            exports.update(note["exports"])
            own.extend(note.get("own", ()))
        if not any((calls, values, objects, exports, changed, own)):
            return None
        found = {"objects": objects, "exports": exports, "changed": changed}
        metadata = {"via": "objects", **found, "own": own, "calls": calls}
        metadata["values"] = values
        return Edge("", "", EdgeType.IMPORTS, metadata)


def _rank(value: FunctionValue) -> tuple[bool, int]:
    """The lowest of several functions with one name is the one to show."""
    return value.on_window, value.depth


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
    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # Functions that a file may name which are in another script of the same page
    page_names: frozenset[str] = frozenset()

    def supported_extensions(self) -> list[str]:
        return [".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts"]

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # VIBE-103: hooks for file-level dependencies and the runtime module hash
    def module_id(self, rel_path: Path, base_module: str = "") -> str:
        return self._module_id(rel_path, base_module)

    def non_runtime_ranges(self, lines: list[str]) -> list[tuple[int, int]]:
        """Imports, re-exports and type-only declarations at the top level."""
        code = [text for text, _ in _CodeLines.clean_all(lines)]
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
            return nodes, share_calls(nodes, self._link_calls(nodes, edges))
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
        cleaned = _CodeLines.clean_all(lines)
        code_lines = [code for code, _ in cleaned]
        importer = file_path.as_posix()
        edges: list[Edge] = self._import_edges(lines, code_lines, rel_module, importer)
        code = "\n".join(code_lines)
        reader = _Reader(code, "\n".join(lines))
        found_values = function_values(code, reader)
        values, left_out = self._one_of_each_name(found_values, code)
        parts = segments(cleaned, values)
        part_offsets = [part.offset for part in parts]
        names_on_line: dict[int, dict[str, list[int]]] = {}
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
        # where calls were looked for: (start, end, caller, file of top-level code)
        searched: list[tuple[int, int, str, str]] = []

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
        def columns_of(name: str, idx: int) -> list[int]:
            """Where line ``idx`` has ``name``, in comments and strings too."""
            if idx not in names_on_line:
                found = names_on_line[idx] = {}
                for word in _WORD.finditer(lines[idx - 1]):
                    text = word[0]
                    if self.member_suffix:
                        text = text.removesuffix(self.member_suffix)
                    found.setdefault(text, []).append(word.start())
            return names_on_line[idx].get(name, [])

        # HC-AI | ticket: FDD-TOOL-CODEMAP
        def harvest(text: str, caller_id: str, module_file: str = "") -> None:
            """Calls in ``text``, the last part of the segment being read."""
            at = part_end - len(text)
            searched.append((at, part_end, caller_id, module_file))
            self._harvest_calls(text, caller_id, edges, module_file, at)

        def declare_value(value: FunctionValue, idx: int, depth_before: int) -> None:
            """Add a function value; its end is already known."""
            self._close_pending_siblings(open_funcs, depth_before, idx - 1)
            if value.owner:
                owner = f"{rel_module}.{value.owner}"
                fnode = new_node(value.name, NodeType.METHOD, idx, parent=owner)
            else:
                fnode = new_node(value.name, NodeType.FUNCTION, idx)
            if value.owner or value.on_window:
                fnode.metadata["object"] = value.owner or "window"
            if value.is_setter:
                fnode.metadata["setter"] = True
            if value.owner and value.on_window:  # `window.App = { ... }`
                fnode.metadata["object_shared"] = True
            if value.owner and value.is_arrow:
                fnode.metadata["is_arrow"] = True
            fnode.metadata["rank"] = _rank(value)
            link_to_outer_function(fnode)
            last = bisect_left(part_offsets, value.end) - 1
            fnode.line_end = parts[last].line_number
            start = value.start - line_offsets[idx - 1]
            end = value.end - line_offsets[fnode.line_end - 1]
            if any(at < start for at in columns_of(value.name, idx)) or any(
                at >= end for at in columns_of(value.name, fnode.line_end)
            ):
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
            harvest(call_tail, fnode.id)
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
                harvest(text, class_stack[-1][0].id)
            else:
                harvest(text, rel_module, importer)

        for position, (idx, line, call_text, offset, value) in enumerate(parts):
            part_end = offset + len(call_text)
            # ``line`` is code only; ``call_text`` also keeps template literals
            delta = line.count("{") - line.count("}")
            following = parts[position + 1 : position + 2]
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
            m_match = self._method_declaration(line) if class_stack else None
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
                    harvest(call_text[len(line) - len(tail) :], mnode.id)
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
                harvest(call_text, open_funcs[-1].node.id)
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

        # HC-AI | ticket: FDD-TOOL-CODEMAP
        def make_wrapped(value: Wrapped, first: int, last: int) -> Node:
            """The node of `const name = wrapper(() => ...)`."""
            fnode = self._make_node(
                nid=f"{rel_module}.{value.name}",
                name=value.name,
                ntype=NodeType.FUNCTION,
                layer=layer,
                domain=domain,
                file_path=str(file_path),
                line_start=first,
                decorators=[],
                fdd=self._find_fdd(fdd_by_line, first),
            )
            fnode.line_end = last
            fnode.metadata["module"] = rel_module
            fnode.metadata["wrapped"] = value.wrapper or True
            if value.is_exported:
                fnode.metadata["exported"] = True
            start = value.start - line_offsets[first - 1]
            end = value.end - line_offsets[last - 1]
            if any(at < start for at in columns_of(value.name, first)) or any(
                at >= end for at in columns_of(value.name, last)
            ):
                fnode.metadata["named_beside"] = True
            return fnode

        calls_text = "\n".join(calls for _, calls in cleaned)
        scopes = Scopes(code, calls_text, reader)
        plain = nodes[:]
        imported = self._imported_names(edges)
        found_in = FoundIn(nodes, edges, lines, line_offsets, scopes, imported)
        wrapped = wrapped_values(reader, self.member_suffix)
        names = {node.name for node in nodes if not node.parent_class}
        names.update(value.name for value in wrapped)
        self._add_values(edges, reader, scopes, names, imported, sorted(searched))
        maybe = self._add_wrapped(found_in, wrapped, make_wrapped)
        self._mark_values(found_in, [*nodes, *maybe], wrapped)
        nodes.extend(maybe)  # until it is known what all have in common

        for node in nodes:
            node.line_end = node.line_end or node.line_start
            if node.name in default_names and not node.parent_class:
                node.metadata["export_default"] = True
            if node.id.removeprefix(f"{rel_module}.") in left_out:
                node.metadata["shares_name"] = True
        self._mark_exported(nodes, code_lines)
        del nodes[len(nodes) - len(maybe) :]
        in_code: dict[str, list[str]] = {}  # the text of each object
        in_source: dict[str, list[str]] = {}
        for owner, span in {(v.owner, v.object_span) for v in values if v.owner}:
            in_code.setdefault(owner, []).append(calls_text[slice(*span)])
            first, last = (bisect_right(line_offsets, at) - 1 for at in span)
            part = lines[first : last + 1]
            part[-1] = part[-1][: span[1] - line_offsets[last]]
            in_source.setdefault(owner, []).extend(part)
        shared = {value.owner for value in values if value.is_mixed} | default_names
        self._mark_objects(nodes, (calls_text, in_code), (source, in_source), shared)
        self._mark_receivers(nodes, edges, reader, scopes, line_offsets)
        self._mark_hashes(lines, plain, [*nodes, *maybe])
        put_in_note(edges, maybe)

        return nodes, edges

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # A function that is named and not called: `rows.map(save)`. Up to ``_link_calls``
    # it is an edge like that of a call, so that all which is found out about calls
    # holds for it, and then a note for the builder.
    def _add_values(
        self,
        edges: list[Edge],
        reader: _Reader,
        scopes: Scopes,
        names: set[str],
        imported: set[str],
        searched: list[tuple[int, int, str, str]],
    ) -> None:
        """Add an edge for each place where a function may be handed on.

        ``searched`` are the parts of the file where calls were looked for.
        """
        names = names | imported | self.page_names
        receivers = imported | self.page_names
        for match in reader.assignments():
            if reader.code.startswith("{", match.end()):
                receivers |= {match["name"], "this"}
        starts = [part[0] for part in searched]
        for found in values_in(reader, scopes, names, receivers):
            position = bisect_right(starts, found.at) - 1
            if position < 0 or found.at >= searched[position][1]:
                continue  # `run(next = save) {` on the line that declares it
            _, _, caller, module_file = searched[position]
            runs = "" if self.member_suffix else found.runs
            metadata: dict[str, Any] = {"at": found.at, "handed": {"runs": runs}}
            if found.receiver:
                metadata["receiver"] = found.receiver
            if module_file:
                metadata["module_level"] = module_file
            edges.append(Edge(caller, found.name, EdgeType.CALLS, metadata))

    def _mark_values(
        self, file: FoundIn, nodes: list[Node], wrapped: list[Wrapped]
    ) -> None:
        """Note what each of these names stands for, and drop those that are no
        function: ["import", name], ["own", node id] or ["page", name]."""
        by_id = {node.id: node for node in nodes}
        places = {value.at for value in wrapped}
        module = nodes[0].metadata["module"] if nodes else ""
        kept: list[Edge] = []
        for edge in file.edges:
            handed = edge.metadata.get("handed")
            if handed is None:
                kept.append(edge)
                continue
            at, name = edge.metadata["at"], edge.target
            line = file.line_of(at)
            handed["place"] = line, at - file.line_offsets[line - 1]
            if "receiver" not in edge.metadata:
                place = file.scopes.variable(name, at)
                target = by_id.get(f"{module}.{name}")
                if name in file.imported and file.scopes.is_import(name, at):
                    handed["is"] = "import", name
                elif place is None and name in self.page_names:
                    handed["is"] = "page", name
                elif place is None or place == HIDDEN or target is None:
                    continue
                elif "wrapped" in target.metadata:
                    if place not in places:
                        continue
                elif target.line_start != file.line_of(place):
                    continue
                handed.setdefault("is", ("own", f"{module}.{name}"))
            kept.append(edge)
        file.edges[:] = kept

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    @staticmethod
    def _mark_hashes(lines: list[str], plain: list[Node], nodes: list[Node]) -> None:
        """Set the fingerprints; ``plain`` are the nodes that no wrapper made.

        The fingerprint of a function leaves out the functions inside it. One whose
        end was misread can seem to hold a wrapped value, and must not lose its lines.
        """
        hashes = named_hashes(lines, [(n.id, n.line_start, n.line_end) for n in nodes])
        if len(nodes) > len(plain):
            hashes.update(
                named_hashes(lines, [(n.id, n.line_start, n.line_end) for n in plain])
            )
        for node in nodes:
            node.metadata["body_hash"] = hashes[node.id]

    # Overridden where the nodes are not of interest
    def _add_wrapped(
        self,
        file: FoundIn,
        values: list[Wrapped],
        make: Callable[[Wrapped, int, int], Node],
    ) -> list[Node]:
        return add_wrapped(file, values, make)

    @staticmethod
    def _imported_names(edges: list[Edge]) -> set[str]:
        """The names that the file imports."""
        return {
            local
            for edge in edges
            if "reexport" not in edge.metadata
            for local in edge.metadata.get("names", ())
        }

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    @staticmethod
    def _one_of_each_name(
        values: list[FunctionValue], code: str
    ) -> tuple[list[FunctionValue], set[str]]:
        """The function values that get a node, and the names of the others.

        Two functions of the same name would have the same id, and the last one
        would hide the other. A function the line rules find comes first, as in
        `function save() {}` with `window.save = () => save()` below it; then the
        one with the fewest braces around it, and of those the last. The code of
        the others counts as part of what is around them.
        """
        names = {value.owner or value.name for value in values}
        taken: set[str] = set()  # by a function or class of the line rules
        classes: set[str] = set()
        for match in _DECLARATION.finditer(code) if names else ():
            if match["name"] in names:
                line = match[0]
                if _CLASS_DECL.match(line):
                    classes.add(match["name"])
                is_open = line.count("(") > line.count(")")
                if any(
                    rule.match(line) for rule in (_FUNC_DECL, _ARROW_CONST, _CLASS_DECL)
                ) or (is_open and _ARROW_OPEN.match(line)):
                    taken.add(match["name"])
        best: dict[tuple[str, str], tuple[bool, int]] = {}
        for value in values:
            key = (value.owner, value.name)
            best[key] = min(best.get(key, _rank(value)), _rank(value))
        kept: list[FunctionValue] = []
        left_out: set[str] = set()
        seen: set[tuple[str, str, bool]] = set()
        for value in values:
            name = f"{value.owner}.{value.name}".lstrip(".")
            is_taken = value.owner in classes if value.owner else value.name in taken
            if is_taken or _rank(value) > best[value.owner, value.name]:
                left_out.add(name)
                continue
            kept.append(value)
            # equally deep, as in `if (a) { var f = ... } else { var f = ... }`
            key = (value.owner, value.name, value.is_setter)
            if key in seen:
                left_out.add(name)
            seen.add(key)
        return kept, left_out

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # `api.save()` can only be linked when it is certain which variable
    # `api` is here, and which function that object has under the name `save`.
    def _mark_receivers(
        self,
        nodes: list[Node],
        edges: list[Edge],
        reader: _Reader,
        scopes: Scopes,
        line_offsets: list[int],
    ) -> None:
        """Note for each method call which variable its receiver is.

        ``metadata["bound"]`` becomes (receiver, what it is): "this", "import",
        "global" for a name the file does not declare, or the record of the object.
        The records come with one more edge, ``via`` "objects", that
        ``_link_calls`` makes ready for the builder.
        """
        placed: list[tuple[Edge, str, int]] = []
        for edge in edges:
            at = edge.metadata.pop("at", None)
            found = None if at is None else _receiver_before(scopes.calls, at)
            if found:
                placed.append((edge, found["receiver"], found.start("receiver")))
        imported = self._imported_names(edges)
        code = reader.code
        objects = object_values(reader)
        records: dict[str, list[dict[str, Any]]] = {}
        if objects:
            records = self._object_records(
                nodes, objects, scopes, imported, line_offsets, reader.times_assigned()
            )
        put_in, puts = self._apply_changes(reader, objects, records, scopes, imported)
        exports = self._listed_exports(code)
        for record in records.get(exports.get(WHOLE, ""), ()):
            for member, *_ in puts.get("exports", ()):
                _take_out(record, member)
        for edge, receiver, at in placed:
            bound: Any = None
            if receiver == "this":
                bound = receiver
            elif _FROM_WINDOW.search(code, max(at - 40, 0), at):
                bound = "global"
            elif receiver in imported and scopes.is_import(receiver, at):
                bound = "import"
            elif receiver in records or self.member_suffix:
                place = scopes.variable(receiver, at)
                own = [r for r in records.get(receiver, ()) if r["at"] == place]
                bound = own[0] if own else "global" if place is None else None
            if bound:
                edge.metadata["bound"] = receiver, bound
        metadata: dict[str, Any] = {
            "via": "objects",
            "records": [record for same in records.values() for record in same],
            # {exported name: variable} where they differ
            "exports": {name: own for name, own in exports.items() if name != own},
            "changed": put_in,
        }
        if self.member_suffix:  # the object may be in another script
            metadata["puts"] = puts
            metadata["scopes"] = scopes
        if any("star" in edge.metadata for edge in edges):
            names = {name for name, own in exports.items() if name == own}
            for match in _OWN_EXPORT.finditer(code):
                if match["variables"]:
                    names.update(reader.declared(match.end()))
                else:
                    names.add(match["name"])
            metadata["own"] = sorted(names)
        edges.append(Edge("", "", EdgeType.IMPORTS, metadata))

    def _object_records(
        self,
        nodes: list[Node],
        objects: list[ObjectValue],
        scopes: Scopes,
        imported: set[str],
        line_offsets: list[int],
        times: Counter[str],
    ) -> dict[str, list[dict[str, Any]]]:
        """What each object has: ``ids`` of nodes, and ``names`` still to look up."""
        by_id = {node.id: node for node in nodes}  # as in the graph, the last one
        records: dict[str, list[dict[str, Any]]] = {}

        def node_at(node_id: str, at: int) -> bool:
            node = by_id.get(node_id)
            return node is not None and node.line_start == bisect_right(
                line_offsets, at
            )

        for item in objects:
            ids: dict[str, str] = {}
            names: dict[str, str] = {}
            for name, member in item.members.items():
                module = nodes[0].metadata["module"] if nodes else ""
                if not member.listed:
                    node_id = f"{module}.{item.name}.{name}"
                    if node_at(node_id, member.start):
                        ids[name] = node_id
                    continue
                if member.listed in imported and scopes.is_import(
                    member.listed, member.at
                ):
                    names[name] = member.listed
                    continue
                node_id = f"{module}.{member.listed}"
                if node_id not in by_id and not self.member_suffix:
                    continue  # no function, so what it is does not matter
                place = scopes.variable(member.listed, member.at)
                if place is None:
                    names[name] = member.listed  # of another script of the page
                elif place != HIDDEN and node_at(node_id, place):
                    ids[name] = node_id
            # `({ api } = make())` declares nothing, but looks like it
            if not (item.is_constant or item.on_window):
                if scopes.variable(item.name, item.at) != item.at:
                    ids, names = {}, {}
            record = {
                "name": item.name,
                "at": item.at,
                "is_constant": item.is_constant,
                "outside": item.on_window or item.depth == 0,
                "on_window": item.on_window,
                "is_alone": times[item.name] == 1,
                "ids": ids,
                "names": names,
            }
            records.setdefault(item.name, []).append(record)
        return records

    def _apply_changes(
        self,
        reader: _Reader,
        objects: list[ObjectValue],
        records: dict[str, list[dict[str, Any]]],
        scopes: Scopes,
        imported: set[str],
    ) -> tuple[dict[str, list[str]], dict[str, list[tuple[str, int, bool]]]]:
        """Take out what `api.save = other` changes in the objects of the file.

        Returns the same for imports, {name: members}, and for every name where that
        is done: {name: (member, place, with `window.` before it)}. The member is
        "*" for any of them and "" when the variable gets another value.
        """
        code = reader.code
        changed: dict[str, set[str]] = {}
        puts: dict[str, list[tuple[str, int, bool]]] = {}
        matches: list[re.Match[str]] = []
        # what the slow patterns can find is rare, so quick ones look for it first
        is_fixed = all(item.is_constant for item in objects)
        if self.member_suffix or not is_fixed or _PUT_IN_MEMBER.search(code):
            matches += _PUT_IN.finditer(code)
        if "Object" in code or "delete" in code:
            matches += _FILLED.finditer(code)
        for match in matches:
            group = "name" if match["name"] else "deleted"
            groups = match.groupdict()
            member = groups.get("member") or "*"
            is_whole = match.re is _PUT_IN and not (groups["member"] or groups["any"])
            if match[group] in ("window", "globalThis"):
                if match.re is not _PUT_IN or not groups["member"]:
                    continue
                group, member = "member", ""  # `window.App = other`
                value = _SPACES.match(code, match.end()).end()
                if reader.is_itself(match[group], value):
                    continue
            name, at = match[group], match.start(group)
            is_global = bool(_FROM_WINDOW.search(code, max(at - 40, 0), at))
            if is_whole and not is_global:
                member = ""
                if code.endswith(".", 0, at) or scopes.in_element(at):
                    continue  # `this.api = x`, `<Row api={api} />`
                if _ONLY_A_TYPE.search(code, max(at - 20, 0), at):
                    continue
            puts.setdefault(name, []).append((member, at, is_global))
            if name in imported and member and not is_global:
                if scopes.is_import(name, at):
                    changed.setdefault(name, set()).add(member)
                    continue
            if name not in records:
                continue
            place = None if is_global else scopes.variable(name, at)
            for record in records[name]:
                if not (member or is_global) and record["is_constant"]:
                    continue
                if record["at"] != at and place in (record["at"], HIDDEN, None):
                    _take_out(record, member)
        return {name: sorted(members) for name, members in changed.items()}, puts

    @staticmethod
    def changes_in(markup: str) -> Edge:
        """What `onclick="App.save = other"` changes, as the note of a script."""
        puts: dict[str, list[tuple[str, int, bool]]] = {}
        for match in _PUT_IN.finditer(markup) if _PUT_IN_MEMBER.search(markup) else ():
            if match["member"] or match["any"]:
                put = match["member"] or "*", match.start(), True
                puts.setdefault(match["name"], []).append(put)
        note = {"via": "objects", "records": [], "changed": {}, "puts": puts}
        return Edge("", "", EdgeType.IMPORTS, note)

    @staticmethod
    def _listed_exports(code: str) -> dict[str, str]:
        """{exported name: variable} of the lists; "" for another value.

        `module.exports = api` is listed as ``WHOLE`` and as "default".
        """
        exports: dict[str, str] = {}
        if "default" in code:
            for match in _DEFAULT_OBJECT.finditer(code):
                exports["default"] = match["name"] or match["frozen"]
        for match in _EXPORT_LIST.finditer(code) if _LISTS.search(code) else ():
            if match["one"]:
                if match["key"]:
                    exports[match["key"][1:]] = match["one"]
                else:
                    exports["default"] = exports[WHOLE] = match["one"]
                continue
            if _FROM_AHEAD.match(code, match.end("list")):
                continue
            for part in match["list"].strip("{}").split(","):
                entry = _LIST_ENTRY.match(part.strip())
                if not entry:
                    continue
                name, other = entry["name"], entry["other"] or entry["name"]
                is_whole = entry.end() == len(part.strip())
                if entry["how"] == "as":
                    exports[other] = name
                else:
                    exports[name] = other if is_whole else ""
        for match in _EXPORTED_VALUE.finditer(code) if exports else ():
            if match["name"] in exports:
                exports[match["name"]] = ""
        return exports

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def _link_calls(self, nodes: list[Node], edges: list[Edge]) -> list[Edge]:
        """Point `App.save()` and `this.save()` at the methods of the object App.

        Only objects of the same file are known here. Any other method call
        keeps the bare name of the method. What `api` surely has as `save` comes
        on top of that: see ``_KnownObjects``.
        """
        by_id = {node.id: node for node in nodes}
        owners = {
            node.metadata["object"]: node.parent_class
            for node in nodes
            if "object" in node.metadata and node.parent_class
        }

        def around(node: Node | None) -> Iterator[Node]:
            """The function itself, then the functions it is written in."""
            seen: set[str] = set()
            while node and node.id not in seen:
                yield node
                seen.add(node.id)
                node = by_id.get(node.metadata.get("nested_in", ""))

        def method_of_this(caller: Node | None) -> Node | None:
            """The method of an object whose `this` the caller has."""
            for node in around(caller):
                if "object" in node.metadata:
                    # an arrow function has the `this` of the code around the object
                    return None if "is_arrow" in node.metadata else node
            return None

        def can_see(caller: Node | None, method: Node) -> bool:
            """False for an object that is local to a function without the caller."""
            home = method.metadata.get("nested_in")
            return not home or any(node.id == home for node in around(caller))

        for node in nodes:
            node.metadata.pop("rank", None)
        notes = [e.metadata for e in edges if e.metadata.get("via") == "objects"]
        edges = [e for e in edges if e.metadata.get("via") != "objects"]
        known = _KnownObjects(notes, edges, by_id)
        calls: list[list[Any]] = []
        # HC-AI | ticket: FDD-TOOL-CODEMAP
        values: list[list[Any]] = []
        for edge in edges:
            handed = edge.metadata.get("handed")
            if handed:
                stands_for = handed.get("is")
                bound = edge.metadata.get("bound")
                if bound:
                    this = method_of_this(by_id.get(edge.source))
                    stands_for = known.find(*bound, edge.target, this)
                elif stands_for:
                    stands_for = known.name(*stands_for)
                if stands_for:
                    owner = edge.metadata.get("in_wrapped", "")
                    in_module = "module_level" in edge.metadata
                    what = [*stands_for, edge.target, handed["runs"]]
                    place = handed["place"]
                    values.append([edge.source, owner, in_module, *what, *place])
                continue
            receiver = edge.metadata.pop("receiver", "")
            bound = edge.metadata.pop("bound", None)
            if not bound and not (receiver and owners):
                continue
            name = edge.target.removesuffix(self.member_suffix)
            caller = by_id.get(edge.source)
            this = method_of_this(caller)
            if receiver == "this":
                owner = this.parent_class if this else ""
            else:
                owner = owners.get(receiver, "")
            method = f"{owner}.{name}"
            if owner and method in by_id:
                if receiver == "this" or can_see(caller, by_id[method]):
                    edge.target = method
            found = known.find(*bound, name, this) if bound else None
            # The edge has the method already; of an import, `found` has the variable
            if found and (found[0] == "import" or found[1] != edge.target):
                in_module: Any = "module_level" in edge.metadata
                # HC-AI | ticket: FDD-TOOL-CODEMAP
                # What a wrapped value runs is a call of the file and one of the value
                owner = edge.metadata.get("in_wrapped", "")
                if owner:
                    calls.append([owner, False, *found, name])
                    in_module = in_module and owner
                calls.append([edge.source, in_module, *found, name])
        edges = [edge for edge in edges if "handed" not in edge.metadata]
        note = known.for_builder(calls, values, is_page=bool(self.member_suffix))
        return [*edges, note] if note else edges

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # STACK-102: an exported function can be used by something outside the
    # files CBM reads (a framework, a URL), so the graph records which ones are.
    def _is_plain_script(self, code: str) -> bool:
        """True when what the file declares at its top level is global."""
        if ES_MODULE.search(code):
            return False
        return not _COMMON_JS.search(code) or bool(_ALSO_A_SCRIPT.search(code))

    def _mark_exported(self, nodes: list[Node], code_lines: list[str]) -> None:
        """Set ``metadata["exported"]`` on what the file exports by name.

        A plain script exports nothing and shares everything: a page, or the host
        that runs it, reaches its functions by name. They count as exported.
        `module.exports = name` is the default export of a CommonJS file.
        """
        code = "\n".join(code_lines)
        is_script = self._is_plain_script(code)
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
        self,
        nodes: list[Node],
        in_code: tuple[str, dict[str, list[str]]],
        in_source: tuple[str, dict[str, list[str]]],
        shared: set[str],
    ) -> None:
        """Set ``metadata["object_shared"]`` on methods of an object used whole.

        `register(App)`, `export { App }` and `Object.values(this)` give every
        method to code that never says its name. Only `App.save` does. As in
        ``_mark_exported``, a plain script shares all it has.

        ``in_code`` and ``in_source`` are the code-only view and the text of the
        file, each with the part inside the braces of every object. The view
        can take code for a string, as after the apostrophe in JSX text, so the
        text is searched as well, for what looks like code. ``shared`` holds the
        objects known to be shared.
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
        # `this` anywhere in the braces: `run: debounce(function () { ... })` is
        # called on the object too, though it is no method of its own here
        code, objects = in_code
        for name, parts in objects.items():
            text = _BOUND_TO_THIS.sub("", self._as_written(" ".join(parts)))
            if _THIS_AS_VALUE.search(text):
                shared.add(name)
        source, objects = in_source
        for name, parts in objects.items():
            text = _BOUND_TO_THIS.sub("", self._as_written("\n".join(parts)))
            if name not in shared and "this" in _used_whole(text):
                shared.add(name)
        shared |= _used_whole(self._as_written(source))
        code = self._as_written(code)
        shared.update(match["name"] for match in _EXPORTED_VARIABLE.finditer(code))
        for match in _EXPORT_LIST.finditer(code):
            shared.update(_IDENTIFIER.findall(match["list"] or match["one"]))
        for match in _VARIABLE_USED_WHOLE.finditer(code):
            if match["name"] not in methods or match["name"] in shared:
                continue
            before = code[max(0, match.start() - 16) : match.start()]
            if not _VARIABLE_KEYWORD.search(before):
                shared.add(match["name"])
        is_script = self._is_plain_script(code)
        for name, held in methods.items():
            for node in held:
                if is_script or name in shared:
                    node.metadata["object_shared"] = True
                if node.id in setters:  # a getter of the same name has the same id
                    node.metadata["setter"] = True

    def _as_written(self, code: str) -> str:
        return code.replace(self.member_suffix, "") if self.member_suffix else code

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
            if tail.strip() and balance <= 0 and expression_ends(tail, next_text):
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
                elif expression_ends(stripped, next_text):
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

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    @staticmethod
    def _method_declaration(line: str) -> re.Match[str] | None:
        """The match for `run(row) {`, but not for `save(row, function (err) {`.

        In a declaration the list of parameters ends before the body opens. If it
        goes on after this line, as in `run(@Body() {`, what is there has to tell.
        """
        match = _METHOD_DECL.match(line)
        if match is None:
            return None
        parameters = line[match.end("name") :]
        end = TypeScriptParser._closing_paren(parameters, 0)
        if end >= 0:
            declared = parameters[end + 1 :].lstrip().startswith((":", "{"))
        elif match.group("name") == "constructor" or match.group("modifiers"):
            declared = True
        else:
            declared = TypeScriptParser._has_parameters(parameters)
        return match if declared else None

    @staticmethod
    def _has_parameters(text: str) -> bool:
        """True when the list that ``text`` opens and does not close is one of
        parameters: `(a, cb = function () {`, but not `(a, function () {`."""
        levels: list[list[str]] = []  # what stands directly in each open bracket
        for char in text:
            if char in "([{":
                levels.append([char])
            elif char in ")]}":
                if len(levels) > 1:
                    levels.pop()
                    levels[-1].append(")" if char == ")" else "_")
            elif levels:
                levels[-1].append(char)
        outer, *inner = ("".join(level) for level in levels)
        if _PARAMETER.search(outer):
            return True
        before = outer
        for level in inner:  # `{ a: { b = 1`, but not the body of `{ a() { b = 1`
            if not before.rstrip().endswith(("(", ",", "...", ":", "{", "[")):
                return False
            if _INNER_DEFAULT.search(level):
                return True
            before = level
        return False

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
        text: str,
        caller_id: str,
        edges: list[Edge],
        module_file: str = "",
        at: int = 0,
    ) -> None:
        """Add a CALLS edge for every call and JSX component found in ``text``.

        With ``module_file`` the call is made by the file's top-level code,
        which is no node: the edge is marked ``module_level`` and the builder
        turns it into a dependency of the file. ``receiver`` is what a method
        is called on; ``_link_calls`` uses it and takes it out again. ``at`` is
        where ``text`` starts in the file; ``_mark_receivers`` uses the place of
        each call.
        """
        found: list[tuple[str, dict[str, Any]]] = []
        for call in _CALL.finditer(text):
            if call.group("name") not in _CALL_BLOCKLIST:
                receiver = call.group("receiver")
                metadata: dict[str, Any] = {"at": at + call.start("name")}
                if receiver:
                    metadata["receiver"] = receiver
                found.append((call.group("name"), metadata))
        for tag in _JSX_TAG.finditer(text):
            place = at + tag.start("name")
            found.append((tag.group("name"), {"via": "jsx", "at": place}))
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
                names = self._import_names(" ".join(clause.split()))
                if names:  # `export * as api from`: {"api": "*"}
                    edge.metadata["names"] = names
                else:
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
            # Not one pattern with the "//" in it: a line of data has thousands of
            # them, and each would be followed to the end of the line
            comment = line.find("//")
            m = _FDD_PATTERN.search(line, comment + 2) if comment >= 0 else None
            if m:
                result[idx] = m.group(1).upper()
        return result

    def _find_fdd(self, fdd_by_line: dict[int, str], line_start: int) -> str:
        for offset in range(0, 6):
            cand = fdd_by_line.get(line_start - offset)
            if cand:
                return cand
        return ""
