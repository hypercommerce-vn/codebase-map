# HC-AI | ticket: FDD-TOOL-CODEMAP
"""`api.cancel()` where `const api = { create, cancel: cancelBooking }`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from codebase_map.config import Config, SourceConfig
from codebase_map.graph.builder import GraphBuilder
from codebase_map.graph.models import Graph
from codebase_map.graph.query import QueryEngine

BOOKINGS = """\
import notify, { refund as giveBack } from "./money";
import { port } from "pg";

function create() {}
const cancelBooking = async () => {
  await create();
};
export const bookings = {
  create, // the usual one
  cancel: cancelBooking,
  refund: giveBack as Refund,
  notify,
  port,
  limit: 5,
  open: port.open,
  save: debounce(create, 300),
  reopen() {
    this.cancel();
  },
};
"""
MONEY = "export function refund() {}\nexport default function tell() {}\n"
LIB = {"lib/bookings.ts": BOOKINGS, "lib/money.ts": MONEY}


def _build(
    root: Path, files: dict[str, str], languages: tuple[str, ...] = ("typescript",)
) -> Graph:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    sources = [SourceConfig(path=".", language=language) for language in languages]
    config = Config(project="shop", sources=sources, project_root=root)
    graph = GraphBuilder(config, use_cache=False).build()
    assert "listed" not in json.dumps(graph.to_dict())
    return graph


def _calls_from(graph: Graph, source: str) -> set[str]:
    """The functions of the project that ``source`` calls."""
    return {
        edge.target
        for edge in graph.edges
        if edge.source == source
        and edge.edge_type.value == "calls"
        and edge.target in graph.nodes
        and "handed" not in edge.metadata
    }


class TestFromAnotherFile:
    @pytest.mark.parametrize(
        ("method", "function"),
        [
            ("create", "lib.bookings.create"),
            ("cancel", "lib.bookings.cancelBooking"),
            ("refund", "lib.money.refund"),
            ("notify", "lib.money.tell"),
            ("reopen", "lib.bookings.bookings.reopen"),
        ],
    )
    def test_each_way_to_list_a_function(
        self, tmp_path: Path, method: str, function: str
    ) -> None:
        page = 'import { bookings } from "./lib/bookings";\n'
        page += f"export function submit() {{\n  bookings.{method}();\n}}\n"
        page += f"function {method}() {{}}\n"
        graph = _build(tmp_path, {**LIB, "page.ts": page})
        assert _calls_from(graph, "page.submit") == {function, f"page.{method}"}

    @pytest.mark.parametrize(
        ("exported", "imported"),
        [
            ("export { api };", 'import { api } from "./lib/api";'),
            ("export default api;", 'import api from "./lib/api";'),
            ("export default Object.freeze(api);", 'import api from "./lib/api";'),
            ("export { api };", 'import { api } from "./lib";'),
            ("export { api };", 'import { renamed as api } from "./lib";'),
            ("export { api };", 'const { api } = require("./lib/api");'),
        ],
    )
    def test_import_forms(self, tmp_path: Path, exported: str, imported: str) -> None:
        graph = _build(
            tmp_path,
            {
                "lib/api.ts": "const load = () => {};\n"
                f"const api: Api = {{ get: load }};\n{exported}\n",
                "lib/index.ts": 'export * from "./api";\n'
                'export { api as renamed } from "./api";\n',
                "page.ts": f"{imported}\nexport const show = () => api.get();\n",
            },
        )
        assert _calls_from(graph, "page.show") == {"lib.api.load"}

    @pytest.mark.parametrize("method", ["port", "limit", "open", "save", "toString"])
    def test_other_properties_are_not_linked(self, tmp_path: Path, method: str) -> None:
        """Then the function of that name in the caller's file may be meant."""
        page = 'import { bookings } from "./lib/bookings";\n'
        page += f"export function submit() {{\n  bookings.{method}();\n}}\n"
        page += f"function {method}() {{}}\n"
        graph = _build(tmp_path, {**LIB, "page.ts": page})
        assert _calls_from(graph, "page.submit") == {f"page.{method}"}

    def test_name_that_is_a_function_only_inside_another_one(
        self, tmp_path: Path
    ) -> None:
        graph = _build(
            tmp_path,
            {
                "lib/api.ts": "function setup() {\n  const load = () => {};\n"
                "  const inner = { load };\n  inner.load();\n}\n"
                "const load = memo(setup);\nexport const api = { load };\n",
                "page.ts": 'import { api, inner } from "./lib/api";\n'
                "export function show() {\n  api.load();\n  inner.load();\n}\n",
            },
        )
        assert _calls_from(graph, "page.show") == set()


class TestInTheSameFile:
    def test_called_by_the_name_in_the_object(self, tmp_path: Path) -> None:
        text = BOOKINGS + "export function submit() {\n  bookings.cancel();\n"
        text += "  bookings\n    .refund();\n}\nbookings.notify();\n"
        graph = _build(tmp_path, {**LIB, "lib/bookings.ts": text})
        assert _calls_from(graph, "lib.bookings.submit") == {
            "lib.bookings.cancelBooking",
            "lib.money.refund",
        }
        assert _calls_from(graph, "lib.bookings.bookings.reopen") == {
            "lib.bookings.cancelBooking"
        }
        assert "lib.money.tell" in graph.metadata["files"]["lib/bookings.ts"]["calls"]

    def test_object_with_the_same_name_inside_a_function(self, tmp_path: Path) -> None:
        """Which one a call means is not known here; other files see the outer."""
        graph = _build(
            tmp_path,
            {
                "app.ts": "function load() {}\nfunction fake() {}\n"
                "export const deps = { get: load };\n"
                "function check() {\n  const deps = { get: fake };\n"
                "  deps.get();\n}\n",
                "page.ts": 'import { deps } from "./app";\n'
                "export const show = () => deps.get();\n",
            },
        )
        assert _calls_from(graph, "app.check") == set()
        assert _calls_from(graph, "page.show") == {"app.load"}

    def test_each_test_case_has_its_own_object(self, tmp_path: Path) -> None:
        case = 'it("{0}", () => {{\n  const {1} = {{ get: {2} }};\n  {1}.get();\n}});\n'
        text = "function load() {}\nfunction fake() {}\n"
        text += case.format("two functions", "deps", "load")
        text += case.format("two functions", "deps", "fake")
        text += case.format("one function", "api", "load")
        text += case.format("one function", "api", "vi.fn()")
        text += case.format("one object", "only", "fake")
        graph = _build(tmp_path, {"app.test.ts": text})
        calls = graph.metadata["files"]["app.test.ts"]["calls"]
        handed = graph.metadata["files"]["app.test.ts"]["handed"]
        assert calls == ["app.test.fake", "app.test.load"]
        assert handed == ["app.test.load"]  # it is only listed


class TestInAPage:
    PAGE = """\
<script>
const App = { save, reset: clearForm };
function save() {}
</script>
<script>
function clearForm() {}
function reset() {
  App.reset();
  form.reset();
}
window.App.save();
</script>
"""

    def test_across_scripts_without_any_js_file(self, tmp_path: Path) -> None:
        graph = _build(tmp_path, {"index.html": self.PAGE}, ("html",))
        assert _calls_from(graph, "index.html.reset") == {"index.html.clearForm"}
        info = graph.metadata["files"]["index.html"]
        assert info["calls"] == ["index.html.clearForm", "index.html.save"]
        assert info["handed"] == ["index.html.clearForm"]

    def test_imported_object(self, tmp_path: Path) -> None:
        page = '<script type="module">\nimport { bookings } from "./lib/bookings.ts";\n'
        page += "function cancel() {\n  bookings.cancel();\n}\n</script>\n"
        graph = _build(tmp_path, {**LIB, "index.html": page}, ("typescript", "html"))
        assert _calls_from(graph, "index.html.cancel") == {"lib.bookings.cancelBooking"}


class TestGraph:
    PAGE = 'import { bookings } from "./lib/bookings";\n'
    PAGE += "export function submit() {\n  bookings.cancel();\n}\n"

    def test_the_list_itself_adds_nothing(self, tmp_path: Path) -> None:
        """No node for the object, and naming a function is not calling it."""
        graph = _build(tmp_path, LIB)
        assert set(graph.nodes) == {
            "lib.bookings.create",
            "lib.bookings.cancelBooking",
            "lib.bookings.bookings.reopen",
            "lib.money.refund",
            "lib.money.tell",
        }
        info = graph.metadata["files"]["lib/bookings.ts"]
        assert info["calls"] == info["handed"]

    def test_impact_lists_the_caller(self, tmp_path: Path) -> None:
        graph = _build(tmp_path, {**LIB, "page.ts": self.PAGE})
        zone = QueryEngine(graph).impact("cancelBooking")
        assert "page.submit" in json.dumps(zone, default=str)

    def test_same_result_from_the_cache(self, tmp_path: Path) -> None:
        fresh = _build(tmp_path, {**LIB, "page.ts": self.PAGE})
        config = Config(
            project="shop",
            sources=[SourceConfig(path=".", language="typescript")],
            project_root=tmp_path,
        )
        for cached_files in (0, 3, 3):
            graph = GraphBuilder(config, use_cache=True).build()
            assert graph.metadata["cache_stats"]["cached"] == cached_files
            assert [e.to_dict() for e in graph.edges] == [
                e.to_dict() for e in fresh.edges
            ]
            assert graph.metadata["files"] == fresh.metadata["files"]
