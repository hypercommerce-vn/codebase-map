# HC-AI | ticket: FDD-TOOL-CODEMAP
"""JavaScript inside HTML pages: `generate` finds its functions and calls."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from codebase_map.cli import main
from codebase_map.config import Config, SourceConfig, detect_languages
from codebase_map.exporters import html_exporter
from codebase_map.graph.builder import GraphBuilder
from codebase_map.graph.impact import ImpactAnalyzer
from codebase_map.graph.models import Graph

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


def _build(language: str = "html", use_cache: bool = False) -> Graph:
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


def _spans(graph: Graph) -> dict[str, tuple[int, int]]:
    return {node.id: (node.line_start, node.line_end) for node in graph.nodes.values()}


def _changed(before: Graph, after: Graph) -> set[str]:
    """Functions whose fingerprint, which snapshot-diff compares, moved."""
    return {
        node_id
        for node_id, node in after.nodes.items()
        if node.metadata["body_hash"] != before.nodes[node_id].metadata["body_hash"]
    }


def _calls(graph: Graph) -> set[tuple[str, str]]:
    """Calls between two functions of the graph."""
    return {
        (edge.source, edge.target)
        for edge in graph.edges
        if edge.edge_type.value == "calls" and edge.target in graph.nodes
    }


class TestGenerate:
    @pytest.mark.parametrize("with_config", [True, False])
    def test_page_with_two_functions(self, project: Path, with_config: bool) -> None:
        """The command a user runs, twice: the second run also sees its own map."""
        (project / "index.html").write_text(TWO_FUNCTIONS, encoding="utf-8")
        if with_config:
            (project / "codebase-map.yaml").write_text(
                "project: page\nsources:\n  - path: .\n    language: html\n",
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
            "<textarea>\n<script>\nfunction ghost() {\n}\n</script></textarea>",
            "<style>/* <script>\nfunction ghost() {\n}\n</script> */</style>",
            '<iframe srcdoc="<script>\nfunction ghost() {\n}\n</script>"></iframe>',
            "<script></script>",
            "",
        ],
    )
    def test_no_javascript(self, project: Path, html: str) -> None:
        graph = _page(project, f"<html>\n{html}\n</html>\n")
        assert graph.nodes == {}
        assert graph.edges == []

    @pytest.mark.parametrize(
        "before",
        [
            "<!-->",
            "<!-- x --!>",
            "<p>x <![foo[ y ]]></p>",
            "<script-list></script-list>",
            "<title-bar><textarea></textarea>",
            "<svg><title/><path d=''/></svg>",
            "<svg><defs><style type='text/css'/></defs></svg>",
            '<a title="use <!-- here">x</a>',
            "<p data-x=don't = / title='>'>it's</p>",
            "<script type='text/babel' data-note=\"a > b\">let a;</script>",
        ],
    )
    def test_script_after_unusual_markup(self, project: Path, before: str) -> None:
        graph = _page(project, f"{before}\n<script>\nfunction a() {{\n}}\n</script>")
        assert _lines(graph) == {"index.html.a": 3}

    @pytest.mark.parametrize(
        "comment",
        [
            "// " + "=" * 110 + " don`t",
            "//" + "=" * 110 + " don`t",
            "/" * 60 + " don`t " + "/" * 60,
            "let n = 1; " + "/" * 60 + " don`t",
            "// " + "https://example.com/ " * 30 + " don`t",
            "let n = 1//" + "=" * 110 + " don`t",
            "let u = [" + "'https://example.com', " * 30 + "]; // don`t",
        ],
    )
    def test_long_comment_stays_a_comment(self, project: Path, comment: str) -> None:
        graph = _page(project, f"<script>\n{comment}\nfunction a() {{\n}}\n</script>")
        assert _lines(graph) == {"index.html.a": 3}

    @pytest.mark.parametrize("line_end", ["\n", "\r\n", "\r"])
    def test_line_endings(self, project: Path, line_end: str) -> None:
        page = "<p>x</p>\n<script>\nlet n;\nfunction a() {\n}\n</script>\n"
        (project / "index.html").write_bytes(page.replace("\n", line_end).encode())
        assert _lines(_build()) == {"index.html.a": 4}

    def test_upper_case_extension(self, project: Path) -> None:
        graph = _page(project, "<script>function a() {\n}</script>", "OLD.HTM")
        assert _lines(graph) == {"OLD.HTM.a": 1}
        assert detect_languages(project) == ["html"]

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
    def test_typical_single_page_tool(self, project: Path) -> None:
        """Calls on the declaration line, and after a nested function."""
        graph = _page(
            project,
            """<script>
const money = (n) => format(n);
function format(n) { return n + " đ"; }
function init() {
  const onReset = () => {
    render();
  };
  form.addEventListener("reset", onReset);
  render();
}
function render() {
  list.innerHTML = items.map((i) => `<li>${money(i)}</li>`).join("");
}
document.addEventListener("DOMContentLoaded", init);
</script>
""",
        )
        assert _calls(graph) == {
            ("index.html.money", "index.html.format"),
            ("index.html.init", "index.html.onReset"),
            ("index.html.init", "index.html.render"),
            ("index.html.onReset", "index.html.render"),
            ("index.html.render", "index.html.money"),
        }

    def test_edit_shows_in_the_edited_function_only(self, project: Path) -> None:
        """What snapshot-diff compares, also for data embedded in a function."""

        def build(image: str) -> Graph:
            return _page(
                project,
                f'<script>\nfunction logo() {{\n  return "{image}";\n}}\n'
                "function other() {\n  return 1;\n}\n</script>\n",
            )

        before, after = build("ab12" * 100 + "A"), build("ab12" * 100 + "B")
        assert _changed(before, after) == {"index.html.logo"}

    def test_edit_beside_a_script_on_the_same_line(self, project: Path) -> None:
        page = "<p>{}</p><script>function a() {{ return 1; }}</script><p>{}</p>"
        before = _page(project, page.format("x", "y"))
        after = _page(project, page.format("changed", "changed"))
        assert _changed(before, after) == set()

    def test_edit_to_a_name_used_by_two_scripts(self, project: Path) -> None:
        script = (
            "<script type=module>\nfunction init() {{\n  return {};\n}}\n</script>\n"
        )
        before = _page(project, script.format(1) + script.format(2))
        after = _page(project, script.format(9) + script.format(2))
        assert _changed(before, after) == {"index.html.init"}

    def test_comment_that_ends_with_a_full_stop(self, project: Path) -> None:
        """The full stop is not a `.` in front of the name on the next line."""

        def build(stop: str) -> Graph:
            return _page(
                project,
                f"<script>\nclass App {{\n  // Adds a row{stop}\n  addRow() {{\n"
                f"    // Save the data{stop}\n    save();\n  }}\n}}\n"
                f"function save() {{\n}}\n// Start{stop}\nsave();\n</script>\n",
            )

        graph = build(".")
        assert set(graph.nodes) == {
            "index.html.App",
            "index.html.App.addRow",
            "index.html.save",
        }
        assert ("index.html.App.addRow", "index.html.save") in _calls(graph)
        assert graph.metadata["files"]["index.html"]["calls"] == ["index.html.save"]
        assert _calls(graph) == _calls(build(""))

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
function clearLater() {
  window?.reset();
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
            ("index.html.clearLater", "index.html.reset"),
            ("index.html.clearAll", "index.html.reset"),
            ("index.html.clearAll", "index.html.rows"),
        }
        names = {e.target for e in graph.edges}
        assert "push" in names  # other methods are reported as in .js files
        assert "catch" not in names

    def test_page_and_script_of_the_same_name(self, project: Path) -> None:
        (project / "index.js").write_text("function run() {\n}\n", encoding="utf-8")
        page = _page(project, "<script>\n\nfunction run() {\n}\n</script>\n")
        script = _build("javascript")
        assert _lines(page) == {"index.html.run": 3}
        assert _lines(script) == {"index.run": 1}


# HC-AI | ticket: FDD-TOOL-CODEMAP
class TestImpact:
    """`impact` on the functions of a page, and on what a page uses."""

    MODULE = "export function start() {}\nexport function stop() {}\n"
    MODULE += "export function never() {}\n"

    @staticmethod
    def _analyzer(project: Path, files: dict[str, str]) -> ImpactAnalyzer:
        for name, text in files.items():
            (project / name).write_text(text, encoding="utf-8")
        config = Config(
            project="page",
            sources=[
                SourceConfig(path=".", language=language)
                for language in ("typescript", "html")
            ],
            project_root=Path("."),
        )
        return ImpactAnalyzer(GraphBuilder(config, use_cache=False).build())

    def test_page_that_imports_a_module(self, project: Path) -> None:
        page = (
            '<script type="module">\n'
            'import { start, stop as halt } from "./app.js";\n'
            "start();\n"
            "function end() { halt(); }\n"
            "</script>\n"
        )
        analyzer = self._analyzer(project, {"app.js": self.MODULE, "a.html": page})

        [start] = analyzer.report("start").matches
        assert (start.status, start.module_level) == ("affected", ["a.html"])
        [stop] = analyzer.report("stop").matches
        assert stop.affected == ["a.html.end"]
        assert [match.mentions["total"] for match in (start, stop)] == [0, 0]
        assert analyzer.report("never").status == "none_found"

    # Each has a use of `save` from api.js next to a `save` of its own, or hides it
    API = "export function save() {}\nexport function other() {}\n"
    SAME_ANSWER = {
        "attribute in the code of a template": (
            'import { other } from "./api.js";\n'
            "function save() {}\n"
            "function submit(on) {\n  save();\n"
            """  el.innerHTML = `<b ${on ? 'data-action="save" x' : ''}></b>`;\n"""
            "}\n",
            "unknown",
        ),
        "member of a renamed import as the base class": (
            'import { save as Base, other } from "./api.js";\n'
            "function save() {}\n"
            "class Page extends Base.Row {\n  row = save();\n}\n",
            "unknown",
        ),
        "renamed import as the base of a class that is a value": (
            'import { save as Base, other } from "./api.js";\n'
            "function save() {}\n"
            "const make = () => class Page extends Base { row = save(); };\n",
            "unknown",
        ),
        "renamed import as the decorator of a property": (
            'import { save as put, other } from "./api.js";\n'
            "function save() {}\n"
            "class Page {\n  @put\n  row = save();\n}\n",
            "unknown",
        ),
        "renamed import put in an object on the line of a function": (
            'import { save as put, other } from "./api.js";\n'
            "function save() {}\n"
            "const submit = () => { save(); return { a: put }; };\n",
            "unknown",
        ),
        "renamed import called in a signature": (
            'import { save as put, other } from "./api.js";\n'
            "function save() {}\n"
            "function submit(cb = put(1)) {\n  save();\n}\n",
            "unknown",
        ),
        "method of an object": (
            'import { other } from "./api.js";\n'
            "function save() {}\n"
            "function submit() { save(); api.save(); }\n",
            "unknown",
        ),
        "method outside functions": (
            'import { other } from "./api.js";\n'
            "function save() {}\n"
            "save();\n"
            "api.save();\n",
            "unknown",
        ),
        "imported function called on window": (
            'import { save } from "./api.js";\nwindow.save();\n',
            "affected",
        ),
        "method of an imported module": (
            'import * as api from "./api.js";\n'
            "function save() {}\n"
            "save();\n"
            "api.save();\n",
            "affected",
        ),
        "nested function of the same name": (
            'import { save } from "./api.js";\n'
            "function dialog() {\n"
            "  function save() {}\n"
            "}\n"
            "save();\n",
            "affected",
        ),
        "comment opener in a string": (
            'import * as api from "./api.js";\n'
            'text.replace("<!--", "");\n'
            "button.onclick = api.save;\n"
            'text.replace("-->", "");\n',
            "unknown",
        ),
        "no use": (
            'import { other } from "./api.js";\n'
            "const row = { save: 1 }; // save it\n",
            "none_found",
        ),
    }

    @pytest.mark.parametrize("case", SAME_ANSWER)
    def test_same_answer_as_for_a_script(self, project: Path, case: str) -> None:
        code, status = self.SAME_ANSWER[case]
        answers = []
        for name, text in (
            ("main.js", code),
            ("main.html", f'<script type="module">{code}</script>'),
        ):
            analyzer = self._analyzer(project, {"api.js": self.API, name: text})
            [match] = [m for m in analyzer.report("save").matches if "api" in m.node.id]
            places = [place.split(":")[1] for place in match.mentions["at"]]
            answers.append((match.status, len(match.module_level), places))
            (project / name).unlink()
        assert answers[0] == answers[1]
        assert answers[1][0] == status

    @pytest.mark.parametrize(
        "markup", ['<button onclick="api.save()">', "<b>{{ save(row) }}</b>"]
    )
    def test_markup_may_mean_another_function(self, project: Path, markup: str) -> None:
        page = (
            f"{markup}\n"
            '<script type="module">\n'
            'import { other } from "./api.js";\n'
            "function save() {}\n"
            "save();\n"
            "</script>\n"
        )
        analyzer = self._analyzer(project, {"api.js": self.API, "a.html": page})

        [match] = [m for m in analyzer.report("save").matches if "api" in m.node.id]
        assert (match.status, match.mentions["at"]) == ("unknown", ["a.html:1"])

    # The page's own save() is called; the line also uses, or may use, another one
    OTHER_USES = {
        "two scripts on one line": (
            "<script>function save() {}</script>"
            "<script>button.onclick = api.save;</script>"
        ),
        "template in a script": (
            "<script>\nfunction save() {}\n</script>\n"
            "<script>save({{ save(row) }});</script>"
        ),
        "markup in a string": (
            "<script>\nfunction save() {}\n</script>\n"
            """<script>save(); add('<b onclick="api.save()">');</script>"""
        ),
        "call in a template string": (
            "<script>\nfunction save() {}\n</script>\n"
            "<script>save(); add(`${save()}`);</script>"
        ),
        "comparison with a renamed import": (
            '<script type="module">\nimport { save as put } from "./api.js";\n'
            "function save() {}\nsave();\nif (a <put) {}</script>"
        ),
        "import that leads nowhere": (
            "<script>\nfunction save() {}\nsave();\n</script>\n"
            '<script type="module">\nimport { save } from "/x/api.js";\n'
            "save();</script>"
        ),
        "renamed import passed on": (
            "<script>\nfunction save() {}\nsave();\n</script>\n"
            '<script type="module">\nimport { save as put } from "./api.js";\n'
            "later(put);</script>"
        ),
    }

    @pytest.mark.parametrize("case", OTHER_USES)
    def test_page_may_use_another_function(self, project: Path, case: str) -> None:
        files = {
            "api.js": self.API,
            "main.js": 'import { other } from "./api.js";\n',
            "a.html": self.OTHER_USES[case],
        }
        analyzer = self._analyzer(project, files)

        [match] = [m for m in analyzer.report("save").matches if "api" in m.node.id]
        last_line = files["a.html"].count("\n") + 1
        assert match.status == "unknown"
        assert f"a.html:{last_line}" in match.mentions["at"]

    def test_import_shown_in_the_text_of_a_page(self, project: Path) -> None:
        page = (
            '<pre>\nimport Form from "./old.js";\n</pre>\n'
            '<script type="module">\n'
            'import Form, { other } from "./form.js";\n'
            "later(Form);\n"
            "</script>\n"
        )
        form = "export default function CustomerForm() {}\nexport function other() {}\n"
        old = "export default function OldForm() {}\n"
        files = {"form.js": form, "old.js": old, "a.html": page}
        analyzer = self._analyzer(project, files)

        [match] = analyzer.report("CustomerForm").matches
        assert (match.status, match.mentions["at"][-1]) == ("unknown", "a.html:6")

    def test_scripts_of_one_page(self, project: Path) -> None:
        page = (
            "<script>\nfunction save() {}\nfunction init() {}\n</script>\n"
            '<script type="module">\n'
            'import { save } from "./api.js";\n'
            "function init() {}\n"
            "function start() { init(); }\n"
            "save();\n"
            "</script>\n"
        )
        analyzer = self._analyzer(project, {"api.js": self.API, "a.html": page})

        found = {m.node.id: m.module_level for m in analyzer.report("save").matches}
        assert found == {"api.save": ["a.html"], "a.html.save": []}
        [init] = analyzer.report("init").matches
        assert (init.affected, init.mentions["total"]) == (["a.html.start"], 0)

    def test_import_in_a_script_that_is_not_read(self, project: Path) -> None:
        page = (
            '<script type="text/typescript">\n'
            'import Form from "./form.js";\n'
            "Form();\n"
            "</script>\n"
            '<script type="module">\nimport { other } from "./form.js";\n</script>\n'
        )
        form = "export default function CustomerForm() {}\nexport function other() {}\n"
        analyzer = self._analyzer(project, {"form.js": form, "a.html": page})

        assert analyzer.report("CustomerForm").status == "unknown"

    def test_same_name_in_two_pages(self, project: Path) -> None:
        page = "<script>\nfunction draw() {}\ndraw();\n</script>\n"
        analyzer = self._analyzer(project, {"a.html": page, "b.html": page})

        matches = analyzer.report("draw").matches
        assert [match.module_level for match in matches] == [["a.html"], ["b.html"]]
        assert not any(match.may_be_incomplete for match in matches)

    def test_attribute_counts_as_a_use(self, project: Path) -> None:
        analyzer = self._analyzer(project, {"index.html": TWO_FUNCTIONS})

        [match] = analyzer.report("addRow").matches
        assert match.status == "unknown"
        assert match.mentions["at"] == ["index.html:4"]

    def test_exported_map_uses_nothing(self, project: Path) -> None:
        graph = _page(project, TWO_FUNCTIONS)
        html_exporter.export_html(graph, project / "map.html")

        after = _build()
        assert "map.html" not in after.metadata["unread"]
        assert after.metadata["mentions"] == graph.metadata["mentions"]


class TestGeneratedCode:
    def test_exported_map_is_not_scanned(self, project: Path) -> None:
        graph = _page(project, TWO_FUNCTIONS)
        html_exporter.export_html(graph, project / "demo" / "map.html")
        again = _build()
        assert _lines(again) == _lines(graph)
        assert again.metadata["stats"]["total_files"] == 1

    def test_bundled_library_next_to_page_code(
        self, project: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        library = "function a(t){return t}function b(n){return a(n)}" * 400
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
        assert (
            "index.html: skipped minified functions on line 5"
            in capsys.readouterr().out
        )

    def test_long_hand_written_line_is_kept(self, project: Path) -> None:
        """AI-written pages build a card's HTML on one line of template text."""
        style = "color: red; padding: 8px; " * 20
        graph = _page(
            project,
            "<script>\nfunction render(rows) {\n"
            "  list.innerHTML = rows.filter((r) => r.name).map((r) => { "
            f"if (r.hidden) return ''; return `<li style=\"{style}\">${{esc(r)}}`;\n"
            "  }).join('');\n  save();\n}\n"
            "function esc(r) { return [r].map((x) => x).filter((x) => x); "
            f"/* {style} */ }}\n"
            "function save() {\n}\n</script>\n",
        )
        assert _lines(graph) == {
            "index.html.render": 2,
            "index.html.esc": 7,
            "index.html.save": 8,
        }
        assert _calls(graph) >= {
            ("index.html.render", "index.html.esc"),
            ("index.html.render", "index.html.save"),
        }

    def test_page_written_in_the_style_of_a_library(self, project: Path) -> None:
        """5,000+ characters without spaces: functions, calls and edits all count."""
        checks = "".join(
            f"if(s[{i}]){{el.textContent=s.map(y=>y*{i}).join('');}}else{{return;}}"
            for i in range(6)
        )

        def build(first: str) -> Graph:
            cards = "\n".join(
                f"function card{i}(d){{{first if i == 3 else ''}const s=d.map(x=>x.v);"
                f"{checks}{checks}card{i + 1}(s);ve(s);}}"
                for i in range(12)
            )
            return _page(
                project,
                f"<script>\nfunction open(rows){{{checks * 20}\n  save();\n}}\n"
                f"{cards}\nfunction card12() {{\n}}\nfunction save() {{\n}}\n"
                "function ve() {\n  save();\n}\n</script>\n",
            )

        graph, edited = build(""), build("alert(1);")
        cards = {f"card{i}" for i in range(13)}
        assert {node.name for node in graph.nodes.values()} == {
            "open",
            "save",
            "ve",
            *cards,
        }
        assert {("index.html.open", "index.html.save")} | {
            (f"index.html.card{i}", f"index.html.{name}")
            for i in range(12)
            for name in (f"card{i + 1}", "ve")
        } <= _calls(graph)
        assert graph.nodes["index.html.open"].line_end == 4
        assert _changed(graph, edited) == {"index.html.card3"}

    def test_library_and_page_code_in_one_script(self, project: Path) -> None:
        """The library's `ve()` is not the page's `ve()`."""
        library = "!function(t){function ve(n){return n}t.x=ve(ve(1))}(this);" * 200
        cells = "<td class='cell'>x</td>" * 20
        page = (
            "\nfunction ve(id) {\n}\nfunction draw() {\n"
            f"  ve('list').innerHTML = `<tr>{cells}</tr>`;\n}}\n</script>\n"
        )
        graph = _page(
            project,
            f"<script>\n{library}{page}",
        )
        assert _lines(graph) == {"index.html.ve": 3, "index.html.draw": 5}
        assert _calls(graph) == {("index.html.draw", "index.html.ve")}
        assert not graph.metadata["files"]["index.html"].get("calls")
        # Pasting the library in changes none of the page's functions
        assert _changed(_page(project, f"<script>\n{page}"), graph) == set()

    def test_long_sum_keeps_its_call(self, project: Path) -> None:
        total = "+".join(["price"] * 30)
        graph = _page(
            project,
            f"<script>\nfunction a(y) {{\n  return {total}+calc(y);\n}}\n"
            "function calc() {\n}\n</script>\n",
        )
        assert _calls(graph) == {("index.html.a", "index.html.calc")}

    @pytest.mark.parametrize("columns", [1, 3, 8, 40])
    def test_long_compact_line_is_kept(self, project: Path, columns: int) -> None:
        """`r=>r.x` without spaces is also how one table row is written by hand."""
        cells = "".join(
            f'<td class="cell">${{rows.map(r=>r.c{i}).filter(x=>x).join("")}}</td>'
            for i in range(columns)
        )

        def build(order: str) -> Graph:
            return _page(
                project,
                "<script>\nfunction render(rows) {\n  $('tb').innerHTML=rows"
                f".sort((a,b)=>{order}).map(r=>`<tr>{cells}${{esc(r.name)}}</tr>`)"
                ".join('');\n  save();\n}\n"
                "function esc(s) {\n}\nfunction save() {\n}\n</script>\n",
            )

        graph, edited = build("a.id-b.id"), build("b.id-a.id")
        assert _calls(graph) == {
            ("index.html.render", "index.html.esc"),
            ("index.html.render", "index.html.save"),
        }
        assert _changed(graph, edited) == {"index.html.render"}

    def test_embedded_data_does_not_hide_the_page_code(self, project: Path) -> None:
        """Also a guard on time: a slow pattern takes minutes on this page."""
        rows = json.dumps(
            [
                {"name": "Cà phê (đá)", "img": f"https://cdn.example.com/{i}.jpg"}
                for i in range(20_000)
            ]
            + [f"s3://photos//{i}.jpg" for i in range(20_000)]
        )
        items = "<li>mục</li><br/>" * 50_000
        image = "data:image/png;base64," + "ab12" * 50_000
        graph = _page(
            project,
            f'<ul>{items}</ul><img src=data:image/png;base64,{"ab/12" * 200_000}>'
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

    def test_same_graph_with_a_page_in_the_project(self, project: Path) -> None:
        """HTML is read only by `language: html` sources."""

        def build() -> tuple[list[dict], list[dict], int]:
            config = Config(
                project="shop",
                sources=[
                    SourceConfig(path=".", language="python"),
                    SourceConfig(path=".", language="typescript"),
                ],
                project_root=Path("."),
            )
            graph = GraphBuilder(config, use_cache=False).build()
            return (
                [node.to_dict() for node in graph.nodes.values()],
                [edge.to_dict() for edge in graph.edges],
                graph.metadata["stats"]["total_files"],
            )

        (project / "data.py").write_text(self.PYTHON, encoding="utf-8")
        (project / "cart.ts").write_text(self.TS, encoding="utf-8")
        before = build()
        assert {node["id"]: node["line_start"] for node in before[0]} == {
            "data.load": 1,
            "data.parse": 5,
            "cart.Cart": 2,
            "cart.Cart.total": 3,
            "cart.sum": 7,
            "cart.reset": 11,
        }
        (project / "index.html").write_text(TWO_FUNCTIONS, encoding="utf-8")
        assert build() == before
        assert detect_languages(project) == ["python", "typescript"]


class TestWithoutConfig:
    """A page next to other code is left out of the map, and the user is told."""

    def _generate(self, capsys: pytest.CaptureFixture[str]) -> tuple[set[str], str]:
        assert main(["generate"]) == 0
        data = json.loads(Path("docs/function-map/graph.json").read_text("utf-8"))
        return {node["id"] for node in data["nodes"]}, capsys.readouterr().out

    def test_page_with_a_library_file(
        self, project: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        (project / "chart.min.js").write_text("function a(){}", encoding="utf-8")
        (project / "index.html").write_text(TWO_FUNCTIONS, encoding="utf-8")
        ids, out = self._generate(capsys)
        assert ids == {"index.html.addRow", "index.html.sumRows"}
        assert "language: html" not in out

    def test_page_next_to_a_script(
        self, project: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        (project / "app.js").write_text("function run() {\n}\n", encoding="utf-8")
        for _ in range(2):  # the second run also finds the exported map
            ids, out = self._generate(capsys)
            assert ids == {"app.run"}
            assert "language: html" not in out
        (project / "index.html").write_text(TWO_FUNCTIONS, encoding="utf-8")
        ids, out = self._generate(capsys)
        assert ids == {"app.run"}
        # The advice works as printed, and keeps the functions of app.js
        advice = out[out.index('{"project": ') :].split("\n\n")[0]
        (project / "codebase-map.json").write_text(advice, encoding="utf-8")
        ids, out = self._generate(capsys)
        assert ids == {"app.run", "index.html.addRow", "index.html.sumRows"}


# HC-AI | ticket: FDD-TOOL-CODEMAP
class TestFunctionsWrittenAsValues:
    """The three ways AI-written single-page tools declare their functions."""

    def test_function_expression(self, project: Path) -> None:
        graph = _page(
            project,
            """<script>
const addRow = function () {
  save();
};
const save = async function () {
  await store.put(rows());
};
var rows = function* () { yield 1; };
</script>
""",
        )
        assert _spans(graph) == {
            "index.html.addRow": (2, 4),
            "index.html.save": (5, 7),
            "index.html.rows": (8, 8),
        }
        assert _calls(graph) == {
            ("index.html.addRow", "index.html.save"),
            ("index.html.save", "index.html.rows"),
        }

    def test_window_function(self, project: Path) -> None:
        graph = _page(
            project,
            """<button onclick="addRow()">Thêm</button>
<script>
(function () {
  window.addRow = function () {
    window.save();
  };
  window.save = () => {
    document.title = "x";
  };
})();
</script>
<script>addRow();</script>
""",
        )
        assert _spans(graph) == {
            "index.html.addRow": (4, 6),
            "index.html.save": (7, 9),
        }
        assert _calls(graph) == {("index.html.addRow", "index.html.save")}
        assert graph.metadata["files"]["index.html"]["calls"] == ["index.html.addRow"]

    def test_object_methods(self, project: Path) -> None:
        """Called through the object, also from another script of the page."""
        graph = _page(
            project,
            """<script>
const App = {
  rows: [],
  init() {
    this.load();
    render();
  },
  save: function () {
    localStorage.setItem("rows", JSON.stringify(App.rows));
  },
  load: () => {
    App.save();
  },
};
function render() {
  save();
}
function save() {
  form.load();
}
</script>
<script>
document.addEventListener("DOMContentLoaded", () => App.init());
function start() {
  window.App.save();
}
</script>
""",
        )
        assert _spans(graph) == {
            "index.html.App.init": (4, 7),
            "index.html.App.save": (8, 10),
            "index.html.App.load": (11, 13),
            "index.html.render": (15, 17),
            "index.html.save": (18, 20),
            "index.html.start": (24, 26),
        }
        assert _calls(graph) == {
            ("index.html.App.init", "index.html.App.load"),
            ("index.html.App.init", "index.html.render"),
            ("index.html.App.load", "index.html.App.save"),
            ("index.html.render", "index.html.save"),
            ("index.html.start", "index.html.App.save"),
        }
        assert graph.metadata["files"]["index.html"]["calls"] == ["index.html.App.init"]

    def test_object_of_another_file(self, project: Path) -> None:
        """A script that imports App does not mean the App of the other script."""
        graph = _page(
            project,
            """<script>
var App = {
  save() {},
};
</script>
<script type="module">
import { App } from "./app.js";
function go() { App.save(); }
</script>
""",
        )
        assert _calls(graph) == set()

    def test_a_wrapper_in_another_script(self, project: Path) -> None:
        graph = _page(
            project,
            """<script>
window.save = () => save(1);
</script>
<script>
function save(a) {
  go();
}
</script>
""",
        )
        assert _spans(graph) == {"index.html.save": (5, 7)}
        assert graph.metadata["files"]["index.html"]["calls"] == ["index.html.save"]

    def test_the_same_name_in_a_callback_of_another_script(self, project: Path) -> None:
        """The function main finds stays; the code of the other one is kept."""
        graph = _page(
            project,
            """<script>
function lam() {
  go();
}
function go() {}
function stop() {}
</script>
<script>
function start() {
  run(() => {
    const lam = function () {
      const inner = () => stop();
    };
  });
}
</script>
""",
        )
        assert _spans(graph)["index.html.lam"] == (2, 4)
        assert graph.nodes["index.html.lam"].metadata["shares_name"]
        assert graph.nodes["index.html.inner"].metadata["nested_in"] == (
            "index.html.start"
        )
        assert _calls(graph) >= {
            ("index.html.lam", "index.html.go"),
            ("index.html.inner", "index.html.stop"),
        }

    def test_the_same_name_equally_deep_in_two_scripts(self, project: Path) -> None:
        block = "<script>\n{\n  const lam = function () {};\n}\n</script>\n"
        graph = _page(project, block + block)
        assert _spans(graph)["index.html.lam"] == (8, 8)
        assert graph.nodes["index.html.lam"].metadata["shares_name"]

    def test_values_in_a_minified_library(self, project: Path) -> None:
        """Its functions stay out of the graph, however they are written."""
        library = "var a=function(t){return t},b={run:function(){return a(1)}};" * 200
        graph = _page(
            project,
            f"<script>\n{library}\nvar b={{go:function(){{}}}};{library}\n"
            "const App = {\n  init: function () {},\n};\n</script>\n",
        )
        assert set(_spans(graph)) == {"index.html.App.init"}
