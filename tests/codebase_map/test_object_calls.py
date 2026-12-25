# HC-AI | ticket: FDD-TOOL-CODEMAP
"""`bookings.create()` in one file, `const bookings = { create() {} }` in another."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from codebase_map.config import Config, SourceConfig
from codebase_map.graph.builder import GraphBuilder
from codebase_map.graph.impact import ImpactReport
from codebase_map.graph.models import Graph
from codebase_map.graph.query import QueryEngine

BOOKINGS = """\
export const bookings = {
  create() {
    return save();
  },
  cancel: async (id) => {
    await save(id);
  },
};
function save() {}
"""
CREATE = "lib.bookings.bookings.create"


def _build(root: Path, files: dict[str, str], use_cache: bool = False) -> Graph:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    languages = ["typescript"]
    languages += [
        name for name in ("html", "py") if any(r.endswith(name) for r in files)
    ]
    languages = [{"py": "python"}.get(name, name) for name in languages]
    sources = [SourceConfig(path=".", language=language) for language in languages]
    config = Config(project="shop", sources=sources, project_root=root)
    graph = GraphBuilder(config, use_cache=use_cache).build()
    assert "receiver" not in json.dumps(graph.to_dict())
    return graph


def _ask(root: Path, files: dict[str, str], query: str) -> ImpactReport:
    return QueryEngine(_build(root, files)).impact_report(query)


def _calls_from(graph: Graph, source: str) -> set[str]:
    return {
        edge.target
        for edge in graph.edges
        if edge.source == source and edge.edge_type.value == "calls"
    }


class TestImportForms:
    @pytest.mark.parametrize(
        ("imported", "call"),
        [
            ('import { bookings } from "./lib/bookings";', "bookings.create()"),
            ('import { bookings } from "./lib/bookings";', "bookings?.create?.()"),
            (
                'import { bookings } from "./lib/bookings";',
                "return bookings\n    // the long form\n    .create()\n    .then(done)",
            ),
            ('import { bookings as api } from "./lib/bookings";', "api.create()"),
            ('import { bookings } from "@/lib/bookings";', "bookings.create()"),
            ('const { bookings } = require("./lib/bookings");', "bookings.create()"),
            ('import { bookings } from "./lib";', "bookings.create()"),
            ('import { store } from "./lib";', "store.create()"),
            ('import { again } from "./lib";', "again.create()"),
        ],
    )
    def test_named(self, tmp_path: Path, imported: str, call: str) -> None:
        graph = _build(
            tmp_path,
            {
                "lib/bookings.ts": BOOKINGS,
                "lib/index.ts": 'export * from "./bookings";\n'
                'export { bookings as store } from "./bookings";\n'
                'import { bookings as again } from "./bookings";\n'
                "export { again };\n",
                "page.ts": f"{imported}\nexport function submit() {{\n  {call};\n}}\n",
            },
        )
        assert _calls_from(graph, "page.submit") - {"then"} == {CREATE}

    @pytest.mark.parametrize(
        ("exported", "imported"),
        [
            ("export default bookings;", 'import api from "./lib/bookings";'),
            ("export default bookings;", 'import api from "./lib";'),
            (
                "export default bookings;",
                'import { default as api } from "./lib/bookings";',
            ),
            (
                "export default Object.freeze(bookings);",
                'import api from "./lib/bookings";',
            ),
        ],
    )
    def test_default_export(self, tmp_path: Path, exported: str, imported: str) -> None:
        graph = _build(
            tmp_path,
            {
                "lib/bookings.ts": BOOKINGS.replace("export const", "const") + exported,
                "lib/index.ts": 'export { default } from "./bookings";\n',
                "page.ts": f"{imported}\nexport const submit = () => api.create();\n",
            },
        )
        assert _calls_from(graph, "page.submit") == {CREATE}

    @pytest.mark.parametrize(
        ("index", "imported", "call"),
        [
            ("", 'import * as api from "./lib/plain";', "api.load()"),
            ("", 'const api = require("./lib/plain");', "api.load()"),
            ('export * from "./plain";', 'import * as api from "./lib";', "api.load()"),
            (
                'export * as plain from "./plain";',
                'import { plain } from "./lib";',
                "plain.load()",
            ),
            (
                'import * as plain from "./plain";\nexport { plain };',
                'import { plain } from "./lib";',
                "plain.load()",
            ),
        ],
    )
    def test_namespace(
        self, tmp_path: Path, index: str, imported: str, call: str
    ) -> None:
        """`import * as api`: its members are the functions of the module."""
        graph = _build(
            tmp_path,
            {
                "lib/plain.ts": "export function load() {}\n",
                "lib/index.ts": index + "\n",
                "page.ts": f"{imported}\nfunction load() {{\n  {call};\n}}\n",
            },
        )
        assert _calls_from(graph, "page.load") == {"lib.plain.load"}

    @pytest.mark.parametrize("end", ["module.exports = api;", "exports = api;"])
    def test_object_that_is_the_whole_module(self, tmp_path: Path, end: str) -> None:
        """`api.save()` is the method, not the function save() of that file."""
        graph = _build(
            tmp_path,
            {
                "api.js": "function save() {}\nfunction load() {}\n"
                f"const api = {{\n  save() {{\n    save();\n  }},\n}};\n{end}\n",
                "main.js": 'const api = require("./api");\n'
                "function go() {\n  api.save();\n  api.load();\n}\n",
            },
        )
        assert _calls_from(graph, "main.go") == {"api.api.save", "load"}

    def test_page_script(self, tmp_path: Path) -> None:
        """Also when the page has a function with the name of the method."""
        graph = _build(
            tmp_path,
            {
                "lib/bookings.js": BOOKINGS,
                "index.html": '<script type="module">\n'
                'import { bookings } from "./lib/bookings.js";\n'
                "function create() {\n  bookings.create();\n  form.create();\n}\n"
                "bookings.cancel(1);\n</script>\n",
            },
        )
        assert _calls_from(graph, "index.html.create") == {CREATE}
        assert graph.metadata["files"]["index.html"]["calls"] == [
            "lib.bookings.bookings.cancel"
        ]

    @pytest.mark.parametrize("own", ["const bookings = { create() {} };", ""])
    def test_only_the_script_that_imports_the_object(
        self, tmp_path: Path, own: str
    ) -> None:
        """The scripts of a page do not see each other's imports."""
        graph = _build(
            tmp_path,
            {
                "lib/bookings.js": BOOKINGS,
                "index.html": f"<script>\n{own}\nfunction one() {{\n"
                "  bookings.create();\n}\n</script>\n"
                '<script type="module">\n'
                'import { bookings } from "./lib/bookings.js";\n'
                "function two() {\n  bookings\n    .create();\n}\n</script>\n",
            },
        )
        found = "index.html.bookings.create" if own else "create"
        assert _calls_from(graph, "index.html.one") == {found}
        assert _calls_from(graph, "index.html.two") == {CREATE}

    def test_an_object_of_another_function_is_not_meant(self, tmp_path: Path) -> None:
        graph = _build(
            tmp_path,
            {
                "lib/bookings.ts": BOOKINGS,
                "page.ts": 'import { bookings } from "./lib/bookings";\n'
                "function test() {\n  const bookings = {\n    create() {},\n  };\n"
                "  bookings.create();\n}\n"
                "function submit() {\n  bookings.create();\n}\n",
            },
        )
        assert _calls_from(graph, "page.submit") == {CREATE}
        assert "page.bookings.create" in _calls_from(graph, "page.test")


class TestImpact:
    FILES = {
        "lib/bookings.ts": BOOKINGS,
        "page.ts": 'import { bookings } from "./lib/bookings";\n'
        "export function submit() {\n  bookings.create();\n}\n"
        "bookings.cancel(1);\n",
    }

    def test_callers_in_other_files_are_listed(self, tmp_path: Path) -> None:
        graph = _build(tmp_path, self.FILES)
        zone = QueryEngine(graph).impact("bookings.create")
        assert "page.submit" in json.dumps(zone, default=str)
        assert graph.metadata["files"]["page.ts"]["calls"] == [
            "lib.bookings.bookings.cancel"
        ]

    def test_same_result_from_the_cache(self, tmp_path: Path) -> None:
        """Three runs: the second one writes the cache that the third one reads."""
        fresh = _build(tmp_path, self.FILES, use_cache=True)
        for _ in range(2):
            cached = _build(tmp_path, self.FILES, use_cache=True)
            assert cached.metadata["cache_stats"]["cached"] == 2
            assert _calls_from(cached, "page.submit") == {CREATE}
            assert [e.to_dict() for e in cached.edges] == [
                e.to_dict() for e in fresh.edges
            ]
            assert cached.metadata["files"] == fresh.metadata["files"]


class TestDoubt:
    """A call that lost its wrong link must not leave "nothing uses this" behind."""

    @pytest.mark.parametrize("call", ["db.query()", "db\n    .query()"])
    @pytest.mark.parametrize("source", ["pg", "./lib/db", "@unknown/db"])
    def test_method_named_like_a_function_of_the_file(
        self, tmp_path: Path, source: str, call: str
    ) -> None:
        files = {
            "lib/db.ts": 'export const db = make("x");\n',
            "users.ts": f'import {{ db }} from "{source}";\nfunction query() {{}}\n'
            f"export function list() {{\n  {call};\n}}\n",
            "main.ts": 'import { list } from "./users";\nlist();\n',
        }
        report = _ask(tmp_path, files, "users.query")
        assert report.status == "unknown"
        [match] = report.matches
        assert match.mentions["at"] == [f"users.ts:{4 + call.count(chr(10))}"]

    def test_the_same_in_a_page(self, tmp_path: Path) -> None:
        files = {
            "index.html": '<script type="module">\nimport { db } from "pg";\n'
            "function query() {}\nfunction list() {\n  db.query();\n}\n"
            "list();\ndb.query();\n</script>\n"
        }
        [match] = _ask(tmp_path, files, "query").matches
        assert match.status == "unknown"
        assert match.mentions["at"] == ["index.html:5", "index.html:8"]

    @pytest.mark.parametrize("use", ["Object.values(plain)", "plain[name]()"])
    def test_module_that_is_exported_as_an_object(
        self, tmp_path: Path, use: str
    ) -> None:
        """`export * as plain`: who uses all of it does not name its functions."""
        files = {
            "lib/plain.ts": "export function load() {}\nexport function store() {}\n",
            "lib/index.ts": 'export * as plain from "./plain";\n',
            "page.ts": 'import { plain } from "./lib";\n'
            f"export function run(name) {{\n  plain.load();\n  return {use};\n}}\n",
        }
        assert _ask(tmp_path, files, "store").status == "unknown"
        assert _ask(tmp_path, files, "load").status == "affected"

    def test_edges_of_every_kind_are_written_without_it(self, tmp_path: Path) -> None:
        """``_build`` looks for what is only meant for the builder."""
        graph = _build(
            tmp_path,
            {
                **TestImpact.FILES,
                "app.py": "import tasks\n\n\ndef receive():\n    run(tasks.send)\n",
                "tasks.py": "def send():\n    pass\n",
            },
        )
        kinds = {edge.metadata.get("via", "") for edge in graph.edges}
        assert kinds == {"", "value"}


class TestNotLinked:
    @pytest.mark.parametrize(
        "imported",
        [
            'import { db } from "pg";',
            'import db from "pg";',
            'import * as db from "pg";',
            'const db = require("pg");',
            'import { db } from "./lib/db";',
            'import db from "./lib/db";',
            'import * as db from "./lib/db";',
        ],
    )
    def test_method_the_project_does_not_define(
        self, tmp_path: Path, imported: str
    ) -> None:
        """db.query() keeps its bare name: it is not this file's own query()."""
        graph = _build(
            tmp_path,
            {
                "lib/db.ts": 'export const db = new Pool("x");\nexport default db;\n',
                "users.ts": f"{imported}\nexport function query() {{\n"
                "  return db.query();\n}\nexport function list() {\n"
                "  db.query();\n  return query();\n}\n",
            },
        )
        assert _calls_from(graph, "users.query") == {"query"}
        assert _calls_from(graph, "users.list") == {"query", "users.query"}

    def test_method_that_is_not_in_the_object(self, tmp_path: Path) -> None:
        graph = _build(
            tmp_path,
            {
                "lib/bookings.ts": BOOKINGS,
                "page.ts": 'import { bookings } from "./lib/bookings";\n'
                "export function save() {\n  bookings.save();\n"
                "  bookings.toString();\n}\n",
            },
        )
        assert _calls_from(graph, "page.save") == {"save", "toString"}

    def test_object_inside_a_function_is_not_exported(self, tmp_path: Path) -> None:
        graph = _build(
            tmp_path,
            {
                "lib/bookings.ts": "export function make() {\n"
                "  const bookings = {\n    create() {},\n  };\n  return bookings;\n}\n"
                "export const bookings = make();\n",
                "page.ts": 'import { bookings } from "./lib/bookings";\n'
                "export function submit() {\n  bookings.create();\n}\n",
            },
        )
        assert _calls_from(graph, "page.submit") == {"create"}

    def test_page_alone(self, tmp_path: Path) -> None:
        """No TS/JS file to look in, so nothing to resolve and nothing to leak."""
        (tmp_path / "index.html").write_text(
            '<script type="module">\nimport { api } from "./api.js";\n'
            "function load() {\n  api.load();\n}\n</script>\n",
            encoding="utf-8",
        )
        graph = _build(tmp_path, {})
        assert graph.nodes == {}
        config = Config(
            project="page",
            sources=[SourceConfig(path=".", language="html")],
            project_root=tmp_path,
        )
        graph = GraphBuilder(config, use_cache=False).build()
        assert _calls_from(graph, "index.html.load") == {"load"}
        assert "receiver" not in json.dumps(graph.to_dict())
