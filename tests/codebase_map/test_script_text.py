# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-102: what the TypeScript parser makes of each place in a script.

``ScriptText`` follows the parser, so most tests hold it against the edges the
parser really makes.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from codebase_map.graph.models import EdgeType, Node
from codebase_map.parsers import typescript_parser
from codebase_map.parsers.script_text import ScriptText
from codebase_map.parsers.typescript_parser import TypeScriptParser

FIXTURES = Path(__file__).parents[1] / "stacks" / "fixtures"
SIGNATURES = """\
import { a } from "./a"; first(1);
import("./x").then(() => second(1));
function one(cb = make(1)) { run(1); }
const two = ({ icon = <Icon /> }) => { return <Row />; };
const three = (
  a = make(2),
  b = make(3)) => { run(2); };
class Four extends mix(Base) { a = make(4);
  five(cb = make(5)) { run(3); }
  @log(make(6))
  six() { run(`${make(7)}`); } // make(8)
  @Input({
    @make(9)
    import: make(10),
  })
  seven = make(11);
}
"""
# HC-AI | ticket: FDD-TOOL-CODEMAP
# Functions written as a value: the parser cuts their lines in segments
VALUES = [
    "const f = function (cb = make(1)) { run(1); };",
    "const f = function (\n  a,\n  cb = make(1)) {\n  run(1);\n};",
    "const f =\n  function (cb = make(1)) {\n  run(1);\n};",
    "const f = async function* named(cb = make(1)) {\n  run(1);\n};",
    "window.f = function (cb = make(1)) {\n  run(1);\n};",
    "window.f = (cb = make(1)) => {\n  run(1);\n};",
    "window.f = x => run(make(1));",
    "make(1); window.f = function () { run(1); };",
    "const f = function () { run(1); }; make(2); // run(3)",
    "function out() {\n  const f = function (cb = make(1)) { run(1); };\n  f();\n}",
    "const App = {\n  init(cb = make(1)) {\n    run(1);\n  },\n};",
    "const App = {\n  save: function (a = make(2)) { run(2); },\n};",
    "const App = {\n  go: (a = make(3)) => run(3), x: make(4),\n};",
    "const App = { a(x = make(1)) { run(1); }, b() { run(App.a); go(2); } };",
    "const App = { [make(1)]() { run(1); }, go() { run(2); } };",
    "const App = {\n  get total() { return make(1); },\n"
    "  set total(v = make(2)) { run(v); },\n};",
    "const App = { async *a(x = make(1)) { run(`${x} ${make(2)}`); } };",
    "const App = { a() { class A extends make(1) { x = run(1); } }, b() {} };",
    # one of two functions with the same name is no segment of its own
    "const f = function (cb = make(1)) { run(1); };\nfunction f(cb = make(2)) {}",
    # forms that are no function value
    "(function (cb = make(1)) {\n  run(1);\n})();",
    "on('x', function (cb = make(1)) { run(1); });",
    "class A {\n  go = function (cb = make(1)) { run(1); };\n}",
    # what the parser cannot tell to be the end of a template literal
    "window.f = x => `a\n${make(1)}",
]


def _read(source: str, name: str = "sample.tsx") -> tuple[list[Node], Counter]:
    """The functions of a script, and how often each name is called in it."""
    nodes, edges = TypeScriptParser()._parse_source(source, Path(name), "")
    calls = Counter(
        edge.target
        for edge in edges
        if edge.edge_type is EdgeType.CALLS
        and edge.metadata.get("via") not in ("nested", "decorator")
    )
    return nodes, calls


def _searched(source: str) -> Counter:
    """The same calls, counted in the text that ``ScriptText`` calls searched."""
    text = ScriptText(source)
    lines = [
        "".join(
            char if text.is_searched(number, column) else " "
            for column, char in enumerate(line)
        )
        for number, line in enumerate(source.split("\n"), 1)
    ]
    found: Counter = Counter()
    for line in lines:
        for match in typescript_parser._CALL.finditer(line):
            if match["name"] not in typescript_parser._CALL_BLOCKLIST:
                found[match["name"]] += 1
        found.update(m["name"] for m in typescript_parser._JSX_TAG.finditer(line))
    return found


class TestSearched:
    def test_the_calls_the_parser_records(self) -> None:
        calls = _read(SIGNATURES)[1]
        assert calls == {"make": 6, "run": 4, "Row": 1}
        assert _searched(SIGNATURES) == calls

    @pytest.mark.parametrize("app", sorted(path.name for path in FIXTURES.iterdir()))
    def test_in_every_script_of_the_sample_apps(self, app) -> None:
        for path in sorted((FIXTURES / app).rglob("*")):
            if path.suffix in (".ts", ".tsx", ".js", ".jsx", ".mjs"):
                source = "\n".join(path.read_text(encoding="utf-8").splitlines())
                assert _searched(source) == _read(source, path.name)[1], path

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    @pytest.mark.parametrize("name", ["a.js", "a.tsx"])
    @pytest.mark.parametrize("source", VALUES)
    def test_in_functions_written_as_values(self, source, name) -> None:
        calls = _read(source, name)[1]
        assert calls["make"] and _searched(source) == calls

    def test_the_line_breaks_are_those_of_the_parser(self) -> None:
        text = ScriptText("run(1);\x0crun(2);\r\nfunction go(a = run(3)) {}")
        assert text.is_searched(2, 0) and not text.is_searched(3, 16)
        assert text.in_signature(3) and not text.in_signature(2)

    def test_a_comment_belongs_to_its_own_line(self) -> None:
        text = ScriptText("go(); // run\nrun(1); make(1);")
        assert not any(text.is_searched(1, column) for column in range(5, 12))

    def test_a_script_the_parser_gives_up_on_has_no_edges(self, monkeypatch) -> None:
        def fail(*_) -> None:
            raise ValueError

        monkeypatch.setattr(TypeScriptParser, "_close_finished", fail)
        text = ScriptText("run(1);\nfunction go() {}")
        assert not text.is_searched(1, 0)
        assert not text.in_signature(2) and not text.is_linked(2, 0)
        assert text.is_value(2, 9)

    @pytest.mark.parametrize("lines", [1, 58, 59, 60, 61])
    def test_a_long_list_of_parameters(self, lines) -> None:
        source = "const go = (\n" + "  a,\n" * (lines - 1)
        source += "  cb = make(1)) => {\n  run(2);\n};\n"
        assert _searched(source) == _read(source)[1]


class TestLinked:
    """Names that have an edge without being a call."""

    @pytest.mark.parametrize(
        "code, linked",
        [
            ("class A extends Base {\n}", True),
            ("export default class A extends Base {\n}", True),
            ("class A extends Base.Row {\n}", False),
            ("const a = () => class A extends Base {};", False),
            ("class A { static B = class C extends Base {};\n}", False),
            ("class A {\n  @Base\n  run() {\n  }\n}", True),
            (
                "class A {\n  @Base({\n    a: 1,\n  })\n\n  @log\n  run() {\n  }\n}",
                True,
            ),
            ("@Base.of()\nclass A {\n}", True),
            ("class A {\n  @Base\n  a = 1;\n  run() {\n  }\n}", False),
            ("window.f = x => class A extends Base {};", True),
            ("const f = function () {}; class A extends Base {}", False),
        ],
    )
    def test_as_the_parser_links_them(self, code, linked) -> None:
        nodes, edges = TypeScriptParser()._parse_source(code, Path("a.ts"), "")
        assert ("Base" in {edge.target for edge in edges}) is linked
        at = code.index("Base")
        line = code.count("\n", 0, at) + 1
        column = at - (code.rfind("\n", 0, at) + 1)
        assert ScriptText(code).is_linked(line, column) is linked


# `X` is part of a type
TYPES = [
    "function go(a: X, b = 1) {\n}",
    "function go(a = 1, b?: X) {\n}",
    "function go(a: string | X = foo) {\n}",
    "function go(a: Map<string, X>) {\n}",
    "function go(a: [Foo, X]) {\n}",
    "function go({ a, b }: { a: Foo; b: X }) {\n}",
    "function go(a?: (e: Foo) => X) {\n}",
    "function go(a = (u: X) => 1) {\n}",
    "function go(a = (b): X => b) {\n}",
    "function go(a = b as X) {\n}",
    "function go(a = new Map<string, X>()) {\n}",
    "function go(a): Promise<X> {\n}",
    "function go(a): a is X {\n}",
    "function go<T extends X>(a: T) {\n}",
    "export const go = (a: X) => {\n};",
    "export const go = async (a = 1): Promise<X> => {\n};",
    "const go: FC<X> = (a) => {\n};",
    "const go = <T extends X>(a: T) => {\n};",
    "const go = (a: Foo) => pick(a, a.b as X);",
    "const go = () => { const a: X = 1; };",
    "const go = (\n  a,\n): Promise<X> => {\n};",
    "class A implements X {\n}",
    "class A extends B<X> {\n}",
    "class A extends B implements C, X {\n}",
    "class A<T extends X> extends B<T> {\n}",
    "class A {\n  run(private a: X): void {\n  }\n}",
    "class A {\n  @Input() a: X;\n}",
    "class A {\n  @Column({ type: 'a' }) a?: Foo | X;\n}",
    "const go: X = function (a = 1) {\n};",
    "const go =\n  function (a: X) {\n};",
    "const go = function <T extends X>(a: T) {\n};",
    "window.go = row => { const a: X = 1; };",
    "window.go = (a: Foo) => pick(a, a.b as X);",
    "window.go = (\n  a,\n): Promise<X> => {\n};",
    "const App = {\n  get total(): X {\n  },\n};",
    "const App = {\n  go: async (a = 1): Promise<X> => {\n  },\n};",
    "const App = {\n  go: <T extends X>(a: T) => {\n  },\n};",
]
# `X` is a value
NAMED = [
    "function go(a = X) {\n}",
    "function go(a: Foo, b: Bar = X) {\n}",
    "function go(on: boolean, a = on ? 1 : X) {\n}",
    "function go(a = { b: 1, c: X }) {\n}",
    "function go(a = pick({ b: X })) {\n}",
    "function go(a = [1, X]) {\n}",
    "function go(a = () => X) {\n}",
    "function go(a = (b: Foo): Bar => X) {\n}",
    "function go({ a = X, b }: Foo) {\n}",
    "function go(a = b ?? X) {\n}",
    "function go(a = `${X}`) {\n}",
    "function go(): void { return { a: X }; }",
    "const go = (a: Foo): Bar => X;",
    "const go = (a: Foo) => ({ b: X });",
    "const go = (\n  a,\n  b = X) => {\n};",
    "class A extends X.Row {\n}",
    "class A extends mix({ a: X }) {\n}",
    "class A<T extends Foo> extends mix(X) implements B {\n}",
    "class A { static B = class extends X {};\n}",
    "@Module({ a: [Foo, X] })\nclass A {\n}",
    "class A {\n  @Input() a: Foo = X;\n}",
    "class A {\n  @X\n  a = 1;\n}",
    # after the signature, or beside it
    "const go = (a: Foo): Bar => { b = (): Foo => 1; return { a: X }; };",
    "const go = (b = function (): Foo { return { a: X }; }) => {\n};",
    "const go = (a: Foo) => 1; [1, X];",
    "class A implements Foo { a: Bar; } go([1, X]);",
    "const go = function (a: Foo) { return X; };",
    "const go = function (a: Foo): Bar { return X; };",
    "window.go = row => X;",
    "window.go = row => { return X; };",
    "const App = { get total(): Foo { return X; } };",
    "const App = { a: (b: Foo) => 1, c: X };",
    "const App = { a(b: Foo) {}, c: X };",
    "const App = { c: X, a(b: Foo) {} };",
]


class TestValueOrType:
    @staticmethod
    def _is_value(code: str) -> bool:
        assert code.count("X") == 1
        at = code.index("X")
        line = code.count("\n", 0, at) + 1
        text = ScriptText(code)
        assert text.in_signature(line)
        return text.is_value(line, at - (code.rfind("\n", 0, at) + 1))

    @pytest.mark.parametrize("code", TYPES)
    def test_types(self, code) -> None:
        assert not self._is_value(code)

    @pytest.mark.parametrize("code", NAMED)
    def test_values(self, code) -> None:
        assert self._is_value(code)

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    @pytest.mark.parametrize(
        "form",
        [
            "const go = function (",
            "const go = async function* named(",
            "window.go = function (",
            "const App = {\n  go: function (",
            "const App = {\n  go(",
            "const App = {\n  async go(",
            "const App = { a() {}, go(",
        ],
    )
    def test_a_function_value_is_judged_like_a_function(self, form) -> None:
        plain = "function go("
        for codes, is_value in ((TYPES, False), (NAMED, True)):
            codes = [code for code in codes if code.startswith(plain)]
            assert len(codes) > 9
            for code in codes:
                code = form + code[len(plain) :] + "\n};"
                assert self._is_value(code) is is_value, code

    def test_a_signature_beyond_the_limit_counts_as_a_value(self) -> None:
        assert self._is_value("function go(" + "a, " * 300 + "b: Foo, X) {\n}")
