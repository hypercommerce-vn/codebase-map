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


def _text(source: str, name: str = "sample.tsx") -> ScriptText:
    return ScriptText(source, {node.line_start for node in _read(source, name)[0]})


def _searched(source: str, name: str = "sample.tsx") -> Counter:
    """The same calls, counted in the text that ``ScriptText`` calls searched."""
    text = _text(source, name)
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
                assert _searched(source, path.name) == _read(source, path.name)[1], path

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
        ],
    )
    def test_as_the_parser_links_them(self, code, linked) -> None:
        nodes, edges = TypeScriptParser()._parse_source(code, Path("a.ts"), "")
        assert ("Base" in {edge.target for edge in edges}) is linked
        at = code.index("Base")
        line = code.count("\n", 0, at) + 1
        column = at - (code.rfind("\n", 0, at) + 1)
        assert _text(code, "a.ts").is_linked(line, column) is linked


class TestValueOrType:
    @staticmethod
    def _is_value(code: str) -> bool:
        assert code.count("X") == 1
        at = code.index("X")
        line = code.count("\n", 0, at) + 1
        text = _text(code, "a.ts")
        assert text.in_signature(line)
        return text.is_value(line, at - (code.rfind("\n", 0, at) + 1))

    @pytest.mark.parametrize(
        "code",
        [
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
        ],
    )
    def test_types(self, code) -> None:
        assert not self._is_value(code)

    @pytest.mark.parametrize(
        "code",
        [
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
        ],
    )
    def test_values(self, code) -> None:
        assert self._is_value(code)

    def test_a_signature_beyond_the_limit_counts_as_a_value(self) -> None:
        assert self._is_value("function go(" + "a, " * 300 + "b: Foo, X) {\n}")
