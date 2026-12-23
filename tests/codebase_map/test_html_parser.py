# HC-AI | ticket: FDD-TOOL-CODEMAP
"""JavaScript inside HTML pages: `generate` finds its functions and calls."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from codebase_map.cli import main
from codebase_map.config import Config, SourceConfig
from codebase_map.exporters import html_exporter
from codebase_map.graph.builder import GraphBuilder
from codebase_map.graph.models import Graph
from codebase_map.parsers.typescript_parser import TypeScriptParser

TWO_FUNCTIONS = """<!DOCTYPE html>
<html>
<body>
<button onclick="addRow()">Thêm</button>
<script>
function addRow() {
  const total = sumRows();
  document.title = total;
}

function sumRows() {
  return 1;
}
</script>
</body>
</html>
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty project that is the working directory, as for a CLI user."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _build(language: str = "javascript", use_cache: bool = False) -> Graph:
    config = Config(
        project="page",
        sources=[SourceConfig(path=".", language=language)],
        project_root=Path("."),
    )
    return GraphBuilder(config, use_cache=use_cache).build()


def _page(project: Path, html: str, name: str = "index.html") -> Graph:
    (project / name).write_text(html, encoding="utf-8")
    return _build()


def _lines(graph: Graph) -> dict[str, int]:
    return {node.id: node.line_start for node in graph.nodes.values()}


def _calls(graph: Graph) -> set[tuple[str, str]]:
    """Calls between two functions of the graph."""
    return {
        (edge.source, edge.target)
        for edge in graph.edges
        if edge.edge_type.value == "calls" and edge.target in graph.nodes
    }


class TestGenerate:
    @pytest.mark.parametrize("language", ["javascript", "typescript", "html"])
    def test_page_with_two_functions(self, project: Path, language: str) -> None:
        """The command a user runs, twice: the second run also sees its own map."""
        (project / "index.html").write_text(TWO_FUNCTIONS, encoding="utf-8")
        (project / "codebase-map.yaml").write_text(
            f"project: page\nsources:\n  - path: .\n    language: {language}\n",
            encoding="utf-8",
        )
        for _ in range(2):
            assert main(["generate"]) == 0
            data = json.loads(Path("docs/function-map/graph.json").read_text("utf-8"))
            assert {n["id"]: (n["file"], n["line_start"]) for n in data["nodes"]} == {
                "index.html.addRow": ("index.html", 6),
                "index.html.sumRows": ("index.html", 11),
            }
            assert ("index.html.addRow", "index.html.sumRows") in {
                (e["source"], e["target"]) for e in data["edges"]
            }
            assert data["metadata"]["stats"]["total_files"] == 1

    def test_same_result_from_the_cache(self, project: Path) -> None:
        (project / "index.html").write_text(TWO_FUNCTIONS, encoding="utf-8")
        fresh, cached = _build(use_cache=True), _build(use_cache=True)
        assert cached.metadata["cache_stats"]["cached"] == 1
        assert _lines(cached) == _lines(fresh)
        assert _calls(cached) == _calls(fresh)


class TestWhichScripts:
    def test_calls_across_scripts_and_modules(self, project: Path) -> None:
        graph = _page(
            project,
            """<script>
function format(n) {
  return String(n);
}
</script>
<p>text</p>
<script
  type="module"
  defer>
import { x } from "./x.js";
export const render = () => {
  format(1);
};
</script>
<SCRIPT TYPE="text/javascript">function start() {
  render();
}</SCRIPT>
""",
        )
        assert _lines(graph) == {
            "index.html.format": 2,
            "index.html.render": 11,
            "index.html.start": 15,
        }
        assert _calls(graph) == {
            ("index.html.render", "index.html.format"),
            ("index.html.start", "index.html.render"),
        }

    @pytest.mark.parametrize(
        "html",
        [
            '<script src="app.js">\nfunction ghost() {\n}\n</script>',
            "<script src>\nfunction ghost() {\n}\n</script>",
            '<script type="application/json">\nfunction ghost() {\n}\n</script>',
            '<script type="application/ld+json">{"function": "ghost()"}</script>',
            '<script type="importmap">{"imports": {}}</script>',
            '<script type="text/template">\nfunction ghost() {\n}\n</script>',
            "<!-- <script>\nfunction ghost() {\n}\n</script> -->",
            "<p>function ghost() { }</p>",
            "<pre>\nfunction ghost() {\n}\n</pre>",
            "<script></script>",
            "",
        ],
    )
    def test_no_javascript(self, project: Path, html: str) -> None:
        graph = _page(project, f"<html>\n{html}\n</html>\n")
        assert graph.nodes == {}
        assert graph.edges == []

    def test_unclosed_brace_stays_in_its_script(self, project: Path) -> None:
        graph = _page(
            project,
            """<script>
function broken() {
  if (x) {
</script>
<script>
helper();
function helper() {
}
</script>
""",
        )
        assert _lines(graph) == {"index.html.broken": 2, "index.html.helper": 7}
        assert _calls(graph) == set()


class TestCallTargets:
    def test_method_with_the_name_of_a_page_function(self, project: Path) -> None:
        """form.reset() is the form's; reset(), window.reset() are the page's."""
        graph = _page(
            project,
            """<script>
function reset() {
}
function rows() {
}
function clearForm() {
  form.reset();
}
function clearAll() {
  window.reset();
  const all = [...rows()];
  list.push(all).catch(alert);
}
</script>
""",
        )
        assert _calls(graph) == {
            ("index.html.clearAll", "index.html.reset"),
            ("index.html.clearAll", "index.html.rows"),
        }
        names = {e.target for e in graph.edges}
        assert "push" in names  # other methods are reported as in .js files
        assert "catch" not in names

    def test_page_and_script_of_the_same_name(self, project: Path) -> None:
        (project / "index.js").write_text("function run() {\n}\n", encoding="utf-8")
        graph = _page(project, "<script>\n\nfunction run() {\n}\n</script>\n")
        assert _lines(graph) == {"index.run": 1, "index.html.run": 3}


class TestGeneratedCode:
    def test_exported_map_is_not_scanned(self, project: Path) -> None:
        graph = _page(project, TWO_FUNCTIONS)
        html_exporter.export_html(graph, project / "demo" / "map.html")
        again = _build()
        assert _lines(again) == _lines(graph)
        assert again.metadata["stats"]["total_files"] == 1

    def test_bundled_library_next_to_page_code(self, project: Path) -> None:
        library = "function a(t){return t}function b(n){return a(n)}" * 40
        d3 = html_exporter._load_d3_bundle()
        graph = _page(
            project,
            f"<script>{d3}</script>\n<script>\n{library}\n"
            "function draw() {\n  return 1;\n}\n</script>\n",
        )
        assert [node.name for node in graph.nodes.values()] == ["draw"]
        assert graph.edges == []
        text = (project / "index.html").read_text(encoding="utf-8")
        line = _lines(graph)["index.html.draw"]
        assert text.split("\n")[line - 1] == "function draw() {"

    def test_embedded_data_does_not_hide_the_page_code(self, project: Path) -> None:
        rows = json.dumps([{"id": i, "name": "Cà phê (đá)"} for i in range(500)])
        image = "data:image/png;base64," + "ab12" * 50_000
        graph = _page(
            project,
            f'<script>\nconst ROWS = {rows};\nconst LOGO = "{image}";\n'
            "// one\u2028line\nfunction show() {\n  total();\n}\n"
            "function total() {\n}\n</script>\n",
        )
        assert _lines(graph) == {"index.html.show": 5, "index.html.total": 8}
        assert _calls(graph) == {("index.html.show", "index.html.total")}


class TestExistingProjects:
    PYTHON = "def load():\n    return parse()\n\n\ndef parse():\n    return 1\n"
    TS = (
        'import { x } from "./x";\n'
        "export class Cart extends Base {\n"
        "  total(): number {\n    return sum(this.items);\n  }\n}\n"
        "export const sum = (n: number[]) => {\n  form.reset();\n  return 1;\n};\n"
        "function reset() {\n  sum([]);\n}\n"
    )

    def test_typescript_files_parse_as_before(self, project: Path) -> None:
        """A .ts file gives exactly what the TS parser alone gives for it."""
        for name in ("cart.ts", "cart.tsx", "cart.js", "cart.jsx"):
            path = Path(name)
            path.write_text(self.TS, encoding="utf-8")
            nodes, edges = GraphBuilder.PARSERS["typescript"]().parse_file(path)
            expected_nodes, expected_edges = TypeScriptParser().parse_file(path)
            assert [n.to_dict() for n in nodes] == [n.to_dict() for n in expected_nodes]
            assert [e.to_dict() for e in edges] == [e.to_dict() for e in expected_edges]
            assert {n.id for n in nodes} == {
                "cart.Cart",
                "cart.Cart.total",
                "cart.sum",
                "cart.reset",
            }

    def test_page_without_script_adds_nothing(self, project: Path) -> None:
        """A Python + TS project gains no node or edge from a plain index.html."""

        def build() -> tuple[list[dict], list[dict]]:
            config = Config(
                project="shop",
                sources=[
                    SourceConfig(path="api", language="python"),
                    SourceConfig(path="web", language="typescript"),
                ],
                project_root=Path("."),
            )
            graph = GraphBuilder(config, use_cache=False).build()
            return (
                [n.to_dict() for n in graph.nodes.values()],
                [e.to_dict() for e in graph.edges],
            )

        (project / "api").mkdir()
        (project / "web").mkdir()
        (project / "api" / "data.py").write_text(self.PYTHON, encoding="utf-8")
        (project / "web" / "cart.ts").write_text(self.TS, encoding="utf-8")
        before = build()
        assert len(before[0]) == 6
        (project / "web" / "index.html").write_text(
            '<div id="root"></div>\n<script type="module" src="/cart.ts"></script>\n',
            encoding="utf-8",
        )
        assert build() == before
