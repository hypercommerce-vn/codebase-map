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
from codebase_map.parsers.script_text import INNER, ScriptText, read_templates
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
        and "handed" not in edge.metadata  # it is named and not called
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

    def test_what_a_method_is_called_on_is_no_part_of_the_call(self) -> None:
        """The parser looks for `api` on the line before; it searches no more text."""
        source = "const api = {\n  save() {\n    make(api\n      // twice\n"
        source += "      .save());\n    make(api) .save();\n  },\n};\n"
        nodes, calls = _read(source)
        assert calls == {"make": 2, "save": 2}
        assert _searched(source) == calls
        text = ScriptText(source)
        assert text.is_searched(5, 7) and text.is_searched(3, 9)
        assert not text.is_searched(4, 9)

    def test_the_line_breaks_are_those_of_the_parser(self) -> None:
        text = ScriptText("run(1);\x0crun(2);\r\nfunction go(a = run(3)) {}")
        assert text.is_searched(2, 0) and not text.is_searched(3, 16)

    def test_a_comment_belongs_to_its_own_line(self) -> None:
        text = ScriptText("go(); // run\nrun(1); make(1);")
        assert not any(text.is_searched(1, column) for column in range(5, 12))

    @pytest.mark.parametrize(
        "place",
        [
            "typescript_parser._FUNC_DECL",
            "script_text.segments",
            "script_text._CLASS_DECL",
        ],
    )
    def test_a_script_that_cannot_be_followed_has_no_edges(
        self, monkeypatch, place
    ) -> None:
        source = "run(1);\nclass A extends Base {}"
        text = ScriptText(source)
        assert text.is_searched(1, 0) and text.is_linked(2, 16)
        monkeypatch.setattr(f"codebase_map.parsers.{place}", None)
        text = ScriptText(source)
        assert not text.is_searched(1, 0) and not text.is_linked(2, 16)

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
            # one decorator among the arguments of another
            ("@Base({\n  a: class {\n    @log b = 1;\n  },\n})\nclass A {\n}", True),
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


# HC-AI | ticket: FDD-TOOL-CODEMAP
def test_a_long_line_of_data_is_not_searched_for_tickets(monkeypatch) -> None:
    """The time of that search grows with the square of the line."""

    class Asked(list):
        search = list.append

    asked = Asked()
    monkeypatch.setattr(typescript_parser, "_FDD_PATTERN", asked)
    line = f'  const icon = "data:image/png;base64,{"iVBOR//A" * 20_000}"; save(1);'
    read = ScriptText(f"function go() {{\n{line}\n}}\n")
    assert read.is_searched(2, line.index("save("))
    assert not read.is_searched(2, line.index("iVBOR"))
    assert asked == []


# HC-AI | ticket: FDD-TOOL-CODEMAP
def test_read_templates() -> None:
    text = "a = `x ${b + 'y'} z`;\nc = `${d ? `e` : 1}`;\nf = `g`;\n"
    marked, literals = read_templates(text)
    assert marked == text.replace("`e`", f"{INNER}e{INNER}")
    assert [text[start:end] for start, end in literals] == [
        "`x ${b + 'y'} z`",
        "`${d ? `e` : 1}`",
        "`g`",
    ]
    parts = [
        [(text[start:end], quoted) for start, end, quoted in part]
        for part in literals.values()
    ]
    assert parts == [
        [("`x ${", False), ("'y'", True), ("} z`", False)],
        [("`${", False), ("`e`", False), ("}`", False)],
        [("`g`", False)],
    ]


def test_read_templates_when_the_parser_lost_its_way() -> None:
    text = "a = `${b`;\nc = 1;\n"
    assert read_templates(text) == (text, {})
