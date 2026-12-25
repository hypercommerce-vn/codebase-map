# HC-AI | ticket: FDD-TOOL-CODEMAP
"""`api.save()`: which variable `api` is, which function `save` is, and what
`impact` may say about the functions that are called this way."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from codebase_map.config import Config, SourceConfig
from codebase_map.graph.builder import GraphBuilder
from codebase_map.graph.impact import ImpactAnalyzer, NodeImpact
from codebase_map.graph.models import Graph
from codebase_map.parsers.typescript_parser import TypeScriptParser

IMPORT = 'import { api } from "./api";\n'


def _build(root: Path, files: dict[str, str]) -> Graph:
    for name, text in files.items():
        (root / name).write_text(text, encoding="utf-8")
    config = Config.auto_detect(root)
    if any(name.endswith(".html") for name in files):
        config.sources = [
            SourceConfig(path=".", language=language)
            for language in ("typescript", "html")
        ]
    return GraphBuilder(config, use_cache=False).build()


def _used(graph: Graph, path: str) -> set[str]:
    """The functions of the project that the file ``path`` calls."""
    nodes = graph.nodes
    found = {
        edge.target
        for edge in graph.edges
        if edge.target in nodes
        and edge.edge_type.value == "calls"
        and edge.metadata.get("via") != "nested"
        and "handed" not in edge.metadata
        and nodes[edge.source].file_path == path
    }
    info = graph.metadata["files"][path]
    return found | {*info.get("calls", ())} - {*info.get("handed", ())}


def _impact(graph: Graph, node_id: str) -> NodeImpact:
    [match] = ImpactAnalyzer(graph).report(node_id).matches
    return match


class TestWhichVariable:
    API = "export const api = { save() {} };\n"

    @pytest.mark.parametrize(
        "code",
        [
            "export function f(x = api) { return api.save(); }",
            "export function f() { run([api, 1], { x: api }); api.save(); }",
            "useEffect(() => { api.save(); }, [api]);",
            "export const F = () => <Row api={api} on={() => api.save()} />;",
            "function g(api) { api.x(); }\nfunction f() { api.save(); }",
            "rows.map((api) => api.x());\napi.save();",
            "for (const api of rows) api.x();\napi.save();",
            "function g() { try { x(); } catch (api) { y(api); }\n  api.save(); }",
            "function g() { var api = 1; }\nfunction f() { api.save(); }",
            "declare function g(api: any): { a: string }\nfunction f() { api.save(); }",
            "interface P { load(api: Api): void }\nfunction f(): T { api.save(); }",
            "class A { api = new Api();\n  run() { api.save(); } }",
            "const o = { api: 1, run: () => api.save() };",
            "let a = 1, b = api;\nconst text = `${api.save()}`;",
            "const { save: put } = api;\napi\n  // twice\n  .save();",
        ],
    )
    def test_the_import(self, tmp_path: Path, code: str) -> None:
        graph = _build(tmp_path, {"api.ts": self.API, "page.tsx": IMPORT + code})
        assert _used(graph, "page.tsx") == {"api.api.save"}

    @pytest.mark.parametrize(
        "code",
        [
            "function f(api) { api.save(); }",
            "function f({ a: [b, api] }: P): Promise<{ x: 1 }> {\n  api.save(); }",
            "function f(a = { b: 1 }, { api } = {}) { api.save(); }",
            "function f(...api) { api.save(); }",
            "const f = async (\n  a: A,\n  api: Api,\n): Promise<void> => {\n"
            "  await api.save();\n};",
            "const f = async api => { await api.save(); };",
            "rows.map(({ api }) => api.save());",
            "rows.map(function (api) { api.save(); });",
            "class A { constructor(private api: Api) { api.save(); } }",
            "class A {\n  run(api) {\n    api\n      .save();\n  }\n}",
            "const o = { run(api) { api.save(); } };",
            "function f() { let a = 1,\n    api = make();\n  api.save(); }",
            "function f() { const { x: { y: [api] } } = make(); api.save(); }",
            "function f() { api.save(); const { api, ...rest }: P = make(); }",
            "function f() { if (x) { var api = make(); } api.save(); }",
            "function f() { function api() {} api.save(); }",
            "try { x(); } catch (api) { api.save(); }",
            "for (const [key, api] of rows) api.save();",
            "for (let i = 0, api = rows[0]; i < 3; i++) { api.save(); }",
            "const text = `${rows.map((api) => api.save())}`;",
            "this.api.save();\nother.api.save();\nwindow.api.save();\napi().save();",
            "api.save = make();\nfunction f() { api.save(); }",
            "Object.assign(api, other);\napi.save();",
            "class A {\n  #api = make();\n  run() { this.#api.save(); }\n}",
            "class A {\n  #api = make();\n  run() {\n    this.#api\n"
            "      .save();\n  }\n}",
            "let api;\n({ api } = make());\napi.save();",
            "function f() { ({ api } = make());\n  api.save(); }",
        ],
    )
    def test_something_else(self, tmp_path: Path, code: str) -> None:
        """Then `save` is still named here, so nothing is said to be unused."""
        graph = _build(tmp_path, {"api.ts": self.API, "page.tsx": IMPORT + code})
        assert _used(graph, "page.tsx") == set()
        assert _impact(graph, "api.api.save").status == "unknown"

    @pytest.mark.parametrize(
        "returned",
        [
            "X extends { a: 1 } ? Y : Z",
            "X extends { a: 1 } ? { b: 2 } : { c: 3 }",
            "X extends (infer U)[] ? { a: U } : never",
            "X extends\n  { a: infer U }\n  ? U\n  : { b: 2 }",
            "keyof { a: 1 }",
            "readonly { a: 1 }[]",
            "{ readonly s: unique symbol }",
            "Promise<\n  { a: 1 }\n>",
            "{\n  a: 1;\n} | {\n  b: 2;\n}",
            "[a: { b: 1 }, c: 2]",
            "() => { a: 1 }",
            "Pick<X, (typeof keys)[number]>",
            " | ".join("{ a: %d }" % number for number in range(80)),
            "{ a: 1 } & " + "Long" * 300,
        ],
    )
    def test_a_parameter_of_a_function_with_a_long_return_type(
        self, tmp_path: Path, returned: str
    ) -> None:
        code = f"function f(api: any): {returned} {{ return api.save(); }}\n"
        graph = _build(tmp_path, {"api.ts": self.API, "page.ts": IMPORT + code})
        assert _used(graph, "page.ts") == set()

    @pytest.mark.parametrize("kind", ["const", "let", "var"])
    @pytest.mark.parametrize(
        "code",
        [
            "const F = () => <Row api={api}/>;",
            "const F = () => (\n  <Row\n    on={() => { x(); }}\n"
            "    api={api}\n  />\n);",
            "const other: typeof api = api;",
            "type api = X;",
            "this.api = 2;\nother.api = 2;\nmake().api = 2;",
            "class K {\n  #api = 1;\n}",
            "window.api = api;",
        ],
    )
    def test_the_object_is_still_the_same(
        self, tmp_path: Path, kind: str, code: str
    ) -> None:
        text = (
            f"function put() {{}}\n{kind} api = {{ save: put }};\n{code}\napi.save();\n"
        )
        assert _used(_build(tmp_path, {"app.tsx": text}), "app.tsx") == {"app.put"}

    @pytest.mark.parametrize(
        ("code", "is_known"),
        [
            ("const api = { save: put };\nk.x = 1;\nclass K { api = 1; }", True),
            ("const api = { save: put };\nk.x = 1;\nenum E { api = 1 }", True),
            ("const api = { save: put };\nwindow.api = other;", False),
            ("let api = { save: put };\napi = other;", False),
            ("let api = { save: put };\napi={save:other};", False),
            # of an object that looks like a declaration, and is none
            ("let api;\nfunction f() {\n  var api = { save: put };\n}", False),
            # a key in quotes counts like any other
            ("const api = { save: put, 'save': other };", False),
            ("const api = { save: put, 'load': other };", True),
            ("const api = { 'save': other, save: put };", True),
        ],
    )
    def test_the_object_gets_another_value(
        self, tmp_path: Path, code: str, is_known: bool
    ) -> None:
        text = f"function put() {{}}\n{code}\napi.save();\n"
        used = _used(_build(tmp_path, {"app.ts": text}), "app.ts")
        assert used == ({"app.put"} if is_known else set())

    @pytest.mark.parametrize(
        ("handler", "is_known"),
        [
            ("App.save = other", False),
            ("window.App.save = other", False),
            ("App[key] = other", False),
            ("App.load = other", True),
            ("x = App.save", True),
        ],
    )
    def test_changed_by_the_markup(
        self, tmp_path: Path, handler: str, is_known: bool
    ) -> None:
        page = f'<button onclick="{handler}">x</button>\n<script>\n'
        page += (
            "function put() {}\nconst App = { save: put };\nApp.save();\n</script>\n"
        )
        used = _used(_build(tmp_path, {"index.html": page}), "index.html")
        assert used == ({"index.html.put"} if is_known else set())

    @pytest.mark.parametrize(
        "start", ["f(api) {\n", "f() {\n  let api: X; api = {};\n"]
    )
    def test_a_variable_with_the_name_of_an_object(
        self, tmp_path: Path, start: str
    ) -> None:
        code = "const api = { save() {} };\n"
        code += f"function {start}  api\n    .save();\n}}\n"
        assert _used(_build(tmp_path, {"app.ts": code}), "app.ts") == set()

    @pytest.mark.parametrize("name", ["app.js", "index.html"])
    def test_a_private_field_with_the_name_of_an_object(
        self, tmp_path: Path, name: str
    ) -> None:
        code = "function put() {}\nconst api = { save: put };\nclass A {\n"
        code += "  #api = make();\n  run() { this.#api.save(); }\n}\n"
        page = f"<script>\n{code}</script>\n" if name == "index.html" else code
        assert _used(_build(tmp_path, {name: page}), name) == set()

    def test_receiver_on_the_line_before(self, tmp_path: Path) -> None:
        code = """const App = {
  init() {
    return this
      .save()
      .then(done);
  },
  async save() {
    const rows = await App

      // every row
      ?.load({ page: 1 });
    [...rows, other.App]
      .stop();
  },
  load() {},
  stop() {},
};
"""
        graph = _build(tmp_path, {"app.ts": code})
        assert _used(graph, "app.ts") == {"app.App.save", "app.App.load"}
        assert _impact(graph, "app.App.save").affected == ["app.App.init"]

    def test_required_inside_another_function(self, tmp_path: Path) -> None:
        code = 'function f() {\n  const api = require("./api");\n  api.save();\n}\n'
        files = {"api.js": "exports.save = save;\nfunction save() {}\n"}
        files["page.js"] = code + "function go() {\n  api.save();\n}\n"
        match = _impact(_build(tmp_path, files), "api.save")
        assert match.affected == ["page.f"]
        assert match.may_be_incomplete

    @pytest.mark.parametrize("name", ["app.js", "index.html"])
    @pytest.mark.parametrize(
        ("code", "is_known"),
        [
            ("window.App = App;", True),
            ("window.App = App", True),
            ("globalThis.App = App;", True),
            ("window.App = App || other;", False),
            ("window.App = App.inner;", False),
            ("window.App = Apps;", False),
            ("App = other;", False),
        ],
    )
    def test_put_on_window(
        self, tmp_path: Path, name: str, code: str, is_known: bool
    ) -> None:
        text = f"function put() {{}}\nvar App = {{ save: put }};\n{code}\n"
        text += "function go() { App.save(); }\n"
        page = f"<script>\n{text}</script>\n" if name == "index.html" else text
        graph = _build(tmp_path, {name: page})
        module = name.removesuffix(".js")
        assert _used(graph, name) == ({f"{module}.put"} if is_known else set())
        assert _impact(graph, f"{module}.put").may_be_incomplete

    @pytest.mark.parametrize(
        ("code", "is_known"),
        [
            ("App.save = other;", False),
            ("window.App.save = other;", False),
            ("App[key] = other;", False),
            ("window.App = other;", False),
            ("window.App = App;", True),
            ("window.App2 = other;", True),
            ("Object.assign(App, other);", False),
            ("Object.assign(window.App, other);", False),
            ("delete App.save;", False),
            ("delete window.App.save;", False),
            ("App.load = other;", True),
            ("function f(App) { App.save = other; }", True),
        ],
    )
    @pytest.mark.parametrize("start", ["const ", "var ", "window."])
    def test_changed_by_another_script(
        self, tmp_path: Path, start: str, code: str, is_known: bool
    ) -> None:
        page = (
            f"<script>\nfunction put() {{}}\n{start}App = {{ save: put }};\n</script>\n"
        )
        page += f"<script>\n{code}\nfunction go() {{ App.save(); }}\n</script>\n"
        graph = _build(tmp_path, {"index.html": page})
        expected = ["index.html.go"] if is_known else []
        assert _impact(graph, "index.html.put").affected == expected
        assert _impact(graph, "index.html.put").may_be_incomplete

    @pytest.mark.parametrize("start", ["const", "var"])
    def test_replaced_by_another_script(self, tmp_path: Path, start: str) -> None:
        """Nothing replaces a `const`: `App = 1` can be the field of a class too."""
        page = f"<script>\nfunction put() {{}}\n{start} App = {{ save: put }};\n"
        page += (
            "</script>\n<script>\nclass K {\n  App = 1;\n}\nApp.save();\n</script>\n"
        )
        used = _used(_build(tmp_path, {"index.html": page}), "index.html")
        assert used == ({"index.html.put"} if start == "const" else set())

    def test_function_of_another_script_that_is_out_of_reach(
        self, tmp_path: Path
    ) -> None:
        page = "<script>\nconst App = { save: put };\nApp.save();\n</script>\n"
        page += "<script>\nfunction f() {\n  function put() {}\n}\n</script>\n"
        graph = _build(tmp_path, {"index.html": page})
        assert _used(graph, "index.html") == set()

    def test_function_that_a_page_calls_on_window(self, tmp_path: Path) -> None:
        page = '<script type="module">\nimport { save } from "./a.js";\n'
        page += "function go() { window.save(); }\n</script>\n"
        files = {"a.js": "export function save() {}\n", "index.html": page}
        graph = _build(tmp_path, files)
        assert _used(graph, "index.html") == {"a.save"}
        assert all("bound" not in edge.metadata for edge in graph.edges)

    def test_changed_by_another_file(self, tmp_path: Path) -> None:
        files = {
            "api.ts": "export const api = { save() {}, load() {} };\n",
            "setup.ts": IMPORT + "api.save = fake;\n",
            "page.ts": IMPORT + "export const f = () => [api.save(), api.load()];\n",
        }
        assert _used(_build(tmp_path, files), "page.ts") == {"api.api.load"}

    @pytest.mark.parametrize(
        ("code", "is_known"),
        [
            ("function go(App) { App.save(); }", False),
            ("function go(App) {\n  App\n    .save();\n}", False),
            ("function go() { const App = make(); App.save(); }", False),
            ("rows.map((App) => App.save());", False),
            ("function go() { App.save(); }", True),
            ("function go(app) {\n  App\n    .save();\n}", True),
            ("function x(App) {}\nfunction go() { window.App.save(); }", True),
        ],
    )
    def test_an_object_of_another_script(
        self, tmp_path: Path, code: str, is_known: bool
    ) -> None:
        page = "<script>\nfunction put() {}\nconst App = { save: put };\n</script>\n"
        page += f"<script>\n{code}\n</script>\n"
        graph = _build(tmp_path, {"index.html": page})
        match = _impact(graph, "index.html.put")
        assert match.may_be_incomplete
        assert match.affected == (["index.html.go"] if is_known else [])

    def test_a_method_of_another_script_after_a_line_break(
        self, tmp_path: Path
    ) -> None:
        page = "<script>\nconst App = { save() {} };\n</script>\n<script>\n"
        page += "function go(App) {\n  App\n    .save();\n}\n</script>\n"
        assert _used(_build(tmp_path, {"index.html": page}), "index.html") == set()

    def test_two_scripts_of_a_page_import_the_same_name(self, tmp_path: Path) -> None:
        script = '<script type="module">\nimport {{ api }} from "{}";\n{}\n</script>\n'
        page = script.format("./a.js", "api.save();") + script.format("./b.js", "")
        files = {"a.js": self.API, "b.js": self.API, "index.html": page}
        assert _used(_build(tmp_path, files), "index.html") == set()


class TestWhichFunction:
    @pytest.mark.parametrize(
        ("module", "function"),
        [
            # the last property of a name counts
            ("export const api = { save: put, save() {} };", "api.api.save"),
            ("export const api = { save() {}, save: put };", "api.put"),
            ("export const api = { save() {}, save: wrap(put) };", ""),
            # another object may have a `save` as well
            ("export const api = { ...base, save: put };", "api.put"),
            ("export const api = { save: put, ...base };", ""),
            ("export const api = { save() {}, [key]: put };", ""),
            ("export const api = { save() {}, set save(x) {} };", "api.api.save"),
            # something is put in its place
            ("export const api = { save() {} };\napi.save = put;", ""),
            ("export const api = { save() {} };\napi[key] = put;", ""),
            ("export const api = { save() {} };\napi.load = put;", "api.api.save"),
            ("export let api = { save() {} };\napi = make();", ""),
            ("export let api = { save: put };\n({ api } = make());", ""),
            ("export var api = { save: put };\nvar api = { save: other };", ""),
            ("export const api = { save() {} };\nif (api == x) {}", "api.api.save"),
            # which `put` is listed
            (
                "export const api = { save: put };\n"
                "function f() {\n  function put() {}\n}",
                "",
            ),
            ("const other = make();\nexport const api = { save: other };", ""),
            ("const api = { save: put };\nmodule.exports = { api: wrap(api) };", ""),
            ("export const api = { save: put, set save(x) {} };", "api.put"),
            ("export const api: Api<X> = { save: put } as const;", "api.put"),
            # which object is exported
            ("const api = { save: put };\nmodule.exports = { api };", "api.put"),
            (
                "const api = { save() {} };\nconst b = { save: put };\n"
                "export { b as api };",
                "api.put",
            ),
            (
                "function f() { const api = { save: put }; }\n"
                "export const api = { save() {} };",
                "api.api.save",
            ),
            ("{ const api = { save: put }; }\nexport const api = make();", ""),
        ],
    )
    def test_in_the_other_file(
        self, tmp_path: Path, module: str, function: str
    ) -> None:
        """The `save` of the file itself is linked too; see test_links_stay.py."""
        text = f"function put() {{}}\n{module}\n"
        page = IMPORT + "function save() {}\nexport const f = () => api.save();\n"
        graph = _build(tmp_path, {"api.ts": text, "page.ts": page})
        assert _used(graph, "page.ts") == {"page.save", function} - {""}

    @pytest.mark.parametrize(
        ("module", "function"),
        [
            ("module.exports = { save: put };\nmodule.exports.save = wrap(two);", ""),
            ("module.exports = { save: put };\nmodule.exports.save = two;", "api.two"),
            ("const x = { save: put };\nmodule.exports = x;\nexports.save = two;", ""),
            (
                "const x = { save: put };\nmodule.exports = x;\nexports.y = 1;",
                "api.put",
            ),
        ],
    )
    def test_module_that_gets_another_function(
        self, tmp_path: Path, module: str, function: str
    ) -> None:
        api = f"function put() {{}}\nfunction two() {{}}\n{module}\n"
        page = 'const api = require("./api");\napi.save();\n'
        graph = _build(tmp_path, {"api.js": api, "page.js": page})
        assert _used(graph, "page.js") == ({function} if function else set())

    def test_module_that_lists_another_value(self, tmp_path: Path) -> None:
        """`{ save: save.bind(null) }` is not known to be the function `save`."""
        api = "function save() {}\nmodule.exports = { save: save.bind(null) };\n"
        page = 'const api = require("./api");\napi.save();\n'
        assert not _used(_build(tmp_path, {"api.js": api, "page.js": page}), "page.js")

    @pytest.mark.parametrize("listed", ["save: put", "save() {}"])
    def test_function_inside_another_one(self, tmp_path: Path, listed: str) -> None:
        """The caller cannot name it, but it can call it through the object."""
        code = (
            f"function f() {{\n  function put() {{}}\n  window.App = {{ {listed} }};\n"
        )
        code += "}\nfunction go() {\n  App.save();\n}\n"
        graph = _build(tmp_path, {"app.js": code})
        called = "app.put" if "put" in listed else "app.App.save"
        assert "app.go" in _impact(graph, called).affected

    def test_what_a_module_passes_on(self, tmp_path: Path) -> None:
        """An own variable hides what `export *` has; two of them hide each other."""
        api = "export const {0} = {{ save() {{}} }};\nexport const both = {0};\n"
        page = 'import { a, b, c, both } from "./all";\n'
        page += "a.save();\nb.save();\nc.save();\nboth.save();\n"
        files = {
            "one.ts": api.format("a") + "export const c = { save() {} };\n",
            "two.ts": api.format("b") + "export const c = { save() {} };\n",
            "all.ts": 'export * from "./one";\nexport * from "./two";\n'
            "export const b = make();\n",
            "page.ts": page,
        }
        assert _used(_build(tmp_path, files), "page.ts") == {"one.a.save"}

    @pytest.mark.parametrize(
        ("exported", "called"),
        [
            ('export { api2 as api } from "./z";', "z.api2.save"),
            ('export * from "./z";', "z.api.save"),
            ('export { api };\nexport * from "./z";', "a.api.save"),
            ("export { api };", "a.api.save"),
        ],
    )
    def test_a_variable_that_the_file_does_not_export(
        self, tmp_path: Path, exported: str, called: str
    ) -> None:
        files = {
            "a.ts": f"const api = {{ save() {{}} }};\n{exported}\n",
            "z.ts": "export const api = { save() {} };\n"
            "export const api2 = { save() {} };\n",
            "page.ts": 'import { api } from "./a";\n'
            "export function go() {\n  api.save();\n}\n",
        }
        graph = _build(tmp_path, files)
        assert _used(graph, "page.ts") == {called}
        for node_id in ("a.api.save", "z.api.save", "z.api2.save"):
            match = _impact(graph, node_id)
            assert match.affected == (["page.go"] if node_id == called else [])
            assert match.status == ("affected" if node_id == called else "unknown")

    @pytest.mark.parametrize(
        ("exported", "called"),
        [
            ('export { put as save } from "./z";', "z.put"),
            ('export * from "./z";', "z.save"),
            ('import { put as save2 } from "./z";\nexport { save2 as save };', "z.put"),
            ('export { save };\nexport * from "./z";', "a.save"),
        ],
    )
    def test_a_function_that_the_file_does_not_export(
        self, tmp_path: Path, exported: str, called: str
    ) -> None:
        files = {
            "a.ts": f"function save() {{}}\n{exported}\n",
            "z.ts": "export function save() {}\nexport function put() {}\n",
            "page.ts": 'import * as api from "./a";\n'
            "export function go() {\n  api.save();\n}\n",
        }
        graph = _build(tmp_path, files)
        assert _used(graph, "page.ts") == {called}
        assert _impact(graph, called).affected == ["page.go"]
        for node_id in {"a.save", "z.save"} - {called}:
            assert _impact(graph, node_id).status == "unknown"

    def test_an_import_that_the_file_does_not_export(self, tmp_path: Path) -> None:
        api = "export const api = { save() {} };\n"
        files = {
            "x.ts": api,
            "z.ts": api,
            "a.ts": 'import { api } from "./x";\nexport * from "./z";\n',
            "page.ts": 'import { api } from "./a";\napi.save();\n',
        }
        assert _used(_build(tmp_path, files), "page.ts") == {"z.api.save"}

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    @pytest.mark.parametrize(
        "own",
        [
            "export class NAME {}",
            "@Page() export class NAME {}",
            "export abstract class NAME {}",
            "export enum NAME { A }",
            "export const enum NAME { A }",
            "export namespace NAME {}",
            "export function NAME() {}",
            "export const a = 1, NAME = make();",
            "export const a = 1,\n  NAME = make();",
            "export const { NAME } = make();",
            "export const {\n  a,\n  b: NAME,\n} = make();",
            "export const a = f(1, 2), NAME = make();",
            "export const a = {\n  b: 1,\n}, NAME = make();",
            "export const a = `\n  b\n`, NAME = make();",
            "export const { a: { b, c: [NAME] } = {} } = make();",
            "export const { a, ...NAME } = make();",
        ],
    )
    def test_an_own_export_hides_the_one_passed_on(
        self, tmp_path: Path, own: str
    ) -> None:
        files = {
            "z.ts": "export const api = { save() {} };\nexport function load() {}\n",
            "a.ts": f"{own.replace('NAME', 'api')}\n{own.replace('NAME', 'load')}\n"
            'export * from "./z";\n',
            "page.ts": 'import { api } from "./a";\nimport * as all from "./a";\n'
            "api.save();\nall.load();\n",
        }
        assert _used(_build(tmp_path, files), "page.ts") <= {"a.load"}

    @pytest.mark.parametrize(
        "own",
        [
            "class NAME {}",
            "enum NAME { A }",
            "export default class NAME {}",
            "const NAME = make();\nexport const a = { users, NAME, orders };",
            "export const a = on ? other : NAME;",
            "export const a = create(config, NAME, { b: 1 });",
            'export const a = { NAME: "Name", b: 1 };',
            "export const { a = NAME, NAME: b } = make();",
            "export const a: Map<string, { b: NAME }> = make();",
            "export const a = 1\nconst b = 2, NAME = 3",
        ],
    )
    def test_what_is_not_exported_by_name_hides_nothing(
        self, tmp_path: Path, own: str
    ) -> None:
        files = {
            "z.ts": "export const api = { save() {} };\nexport function load() {}\n",
            "a.ts": f"{own.replace('NAME', 'api')}\n" f'export * from "./z";\n',
            "b.ts": f"{own.replace('NAME', 'load')}\n" f'export * from "./z";\n',
            "page.ts": 'import { api } from "./a";\nimport * as all from "./b";\n'
            "api.save();\nall.load();\n",
        }
        assert _used(_build(tmp_path, files), "page.ts") == {"z.api.save", "z.load"}

    def test_files_that_pass_on_each_other(self, tmp_path: Path) -> None:
        files = {
            "a.ts": 'export * from "./b";\n',
            "b.ts": 'export * from "./a";\n',
            "page.ts": 'import * as all from "./a";\nall.save();\n',
        }
        assert _used(_build(tmp_path, files), "page.ts") == set()

    @pytest.mark.parametrize(
        "code",
        [
            "var api = other();\nvar api = { save: put };\n",
            "var api = { save: put };\nvar api = other();\n",
            # the function is there first, whatever the order of the lines
            "var put = other();\nconst api = { save: put };\n",
        ],
    )
    def test_two_variables_of_one_name(self, tmp_path: Path, code: str) -> None:
        for text in (f"function put() {{}}\n{code}", f"{code}function put() {{}}\n"):
            graph = _build(tmp_path, {"app.ts": f"{text}api.save();\n"})
            assert _used(graph, "app.ts") == set()

    def test_an_object_with_the_name_of_its_method(self, tmp_path: Path) -> None:
        files = {
            "log.ts": "export const log = { log() {} };\n",
            "page.ts": 'import { log } from "./log";\nlog.log();\n',
        }
        graph = _build(tmp_path, files)
        assert _used(graph, "page.ts") == {"log.log.log"}
        assert not _impact(graph, "log.log.log").may_be_incomplete

    def test_module_exports_as_a_whole(self, tmp_path: Path) -> None:
        files = {
            "api.js": "function put() {}\nconst api = { save: put };\n"
            "module.exports = api;\n",
            "page.js": 'const store = require("./api");\nstore.save();\n',
        }
        assert _used(_build(tmp_path, files), "page.js") == {"api.put"}

    def test_function_of_a_module_that_is_not_exported(self, tmp_path: Path) -> None:
        files = {
            "api.ts": "function save() {}\nexport function load() {}\n",
            "page.ts": 'import * as api from "./api";\napi.save();\napi.load();\n',
        }
        assert _used(_build(tmp_path, files), "page.ts") == {"api.load"}


class TestImpact:
    """A link must not make another function look unused, nor hide a doubt."""

    LISTED = (
        "export function put() {}\nexport function save() {}\n"
        "export const api = { save: put, drop: save };\n"
    )

    @pytest.mark.parametrize(
        ("api", "use", "called"),
        [
            ("export const api = { save() {} };", "api.save();", "api.api.save"),
            ("export const api = { save: put };", "api.save();", "api.put"),
            ("export function save() {}", "all.save();", "api.save"),
            ("export const api = { save: put };", "api\n    .save();", "api.put"),
        ],
    )
    def test_the_caller_is_listed(
        self, tmp_path: Path, api: str, use: str, called: str
    ) -> None:
        page = IMPORT + 'import * as all from "./api";\n'
        page += f"export function submit() {{\n  {use}\n}}\n"
        other = "export const store = { save() {} };\nstore.save();\n"
        files = {
            "api.ts": f"function put() {{}}\n{api}\n",
            "page.ts": page,
            "other.ts": other,
        }
        graph = _build(tmp_path, files)
        assert _impact(graph, called).affected == ["page.submit"]
        # the other `save` is still named in page.ts, and that is said
        other_one = _impact(graph, "other.store.save")
        assert other_one.status == "affected" and other_one.may_be_incomplete

    @pytest.mark.parametrize("home", ["api.ts", "page.ts"])
    @pytest.mark.parametrize("is_module", [False, True])
    @pytest.mark.parametrize(
        ("other", "is_open"), [("", False), ("store.save();", True)]
    )
    def test_every_call_of_the_name_is_known(
        self, tmp_path: Path, home: str, is_module: bool, other: str, is_open: bool
    ) -> None:
        """One more `x.save()` in the same place can be a call of it as well."""
        api = "export const api = { save() {} };\n"
        code = f"api.save();\n{other}\n"
        page = code if is_module else f"function go() {{\n{code}}}\n"
        files = {"api.ts": api, "page.ts": IMPORT + page}
        if home == "page.ts":
            files = {"page.ts": api + page}
        match = _impact(_build(tmp_path, files), f"{home.removesuffix('.ts')}.api.save")
        assert match.status == "affected"
        assert match.may_be_incomplete is is_open

    def test_a_call_by_name_next_to_it(self, tmp_path: Path) -> None:
        """`put()` accounts for the other places here, whatever `api.save()` runs."""
        code = "function put() {}\nconst api = { save: put };\napi.save();\nput();\n"
        match = _impact(_build(tmp_path, {"app.ts": code}), "app.put")
        assert match.mentions["at"] == []

    def test_two_files_with_the_same_id(self, tmp_path: Path) -> None:
        code = "function put() {}\nconst api = { save: put };\napi.save();\n"
        graph = _build(tmp_path, {"app.ts": code, "app.js": code})
        for path in ("app.ts", "app.js"):
            is_here = graph.nodes["app.put"].file_path == path
            assert _used(graph, path) == ({"app.put"} if is_here else set())

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def test_a_file_and_a_folder_with_the_same_id(self, tmp_path: Path) -> None:
        """`orders.api.ts` and `orders/api.ts` are both `orders.api`."""
        (tmp_path / "orders").mkdir()
        api = "export const api = { save() {} };\n"
        files = {"orders.api.ts": api, "orders/api.ts": api}
        for number, home in enumerate(files):
            source = home.removesuffix(".ts")
            page = f'import {{ api }} from "./{source}";\napi.save();\n'
            files = {**files, f"page{number}.ts": page}
        graph = _build(tmp_path, files)
        kept = graph.nodes["orders.api.api.save"].file_path
        for number, home in enumerate(("orders.api.ts", "orders/api.ts")):
            found = {"orders.api.api.save"} if home == kept else set()
            assert _used(graph, f"page{number}.ts") == found

    def test_a_function_with_the_name_of_the_property(self, tmp_path: Path) -> None:
        """`api.save()` runs `put`; for `save` it stays a place to look at."""
        page = IMPORT + "export function submit() {\n  api.save();\n}\n"
        graph = _build(tmp_path, {"api.ts": self.LISTED, "page.ts": page})
        assert _impact(graph, "api.put").affected == ["page.submit"]
        match = _impact(graph, "api.save")
        assert match.may_be_incomplete
        assert match.mentions["at"] == ["api.ts:3", "page.ts:3"]

    @pytest.mark.parametrize(
        "use",
        [
            "export function submit() {\n  api.save();\n}\n",
            "api.save();\n",
            "",
        ],
    )
    def test_the_place_that_lists_a_function_stays_a_doubt(
        self, tmp_path: Path, use: str
    ) -> None:
        """`{ save: put }` gives `put` away, whoever else calls `api.save()`."""
        graph = _build(tmp_path, {"api.ts": self.LISTED, "page.ts": IMPORT + use})
        match = _impact(graph, "api.put")
        assert bool(match.affected or "page.ts" in match.module_level) == bool(use)
        assert "api.ts" in match.module_level
        assert match.may_be_incomplete
        assert match.mentions["at"] == ["api.ts:3"]

    @pytest.mark.parametrize(
        ("code", "line"),
        [
            ("const api = { save: put };\napi.save();\nregister(api);\n", 2),
            (
                "function f() {\n  const api = { save: put };\n  api.save();\n"
                "  return api;\n}\n",
                3,
            ),
            ("const api = { save: put, run() { this.save(); } };\nrun(api);\n", 2),
        ],
    )
    def test_the_same_in_one_file(self, tmp_path: Path, code: str, line: int) -> None:
        graph = _build(tmp_path, {"app.ts": "function put() {}\n" + code})
        match = _impact(graph, "app.put")
        assert match.status == "affected"
        assert match.mentions["at"] == [f"app.ts:{line}"]

    def test_a_call_by_name_explains_its_own_place(self, tmp_path: Path) -> None:
        code = "function put() {}\nexport function f() {\n  api.save();\n  put();\n}\n"
        code += "const api = { save: put };\n"
        graph = _build(tmp_path, {"app.ts": code})
        assert _impact(graph, "app.put").mentions["at"] == ["app.ts:6"]

    def test_export_star_as_a_name(self, tmp_path: Path) -> None:
        """Who uses the module under that name is not followed any further."""
        files = {
            "api.ts": "export function save() {}\nexport function load() {}\n",
            "all.ts": 'export * as api from "./api";\n',
            "page.ts": 'import { api } from "./all";\napi.save();\nrun(api);\n',
        }
        graph = _build(tmp_path, files)
        assert _impact(graph, "api.save").module_level == ["page.ts"]
        assert _impact(graph, "api.load").status == "unknown"
        assert graph.metadata["files"]["api.ts"]["open"] == "loaded_whole"

    def test_a_caller_that_also_gives_the_function_away(self, tmp_path: Path) -> None:
        page = 'import { api, put } from "./api";\n'
        page += "export function submit() {\n  api.save();\n  later(put);\n}\n"
        graph = _build(tmp_path, {"api.ts": self.LISTED, "page.ts": page})
        match = _impact(graph, "api.put")
        assert match.affected == ["page.submit"]
        assert match.mentions["at"] == ["api.ts:3", "page.ts:4"]


class TestDeclaredLaterOnTheLine:
    """`{ send: save, save: () => 2 }` uses one `save` and declares another."""

    @pytest.mark.parametrize(
        "line",
        [
            "const other = { send: save, save: () => 2 };",
            "const other = { send: save, save() {} };",
            "const other = { send: save, async save() {} };",
            "const other = { send: save, save: function () {} };",
        ],
    )
    @pytest.mark.parametrize("page", [False, True])
    def test_the_use_is_seen(self, tmp_path: Path, line: str, page: bool) -> None:
        code = f"function save() {{}}\n{line}\n"
        name = "index.html" if page else "app.ts"
        text = f"<script>\n{code}</script>\n" if page else code
        graph = _build(tmp_path, {name: text})
        match = _impact(graph, f"{name.removesuffix('.ts')}.save")
        assert match.may_be_incomplete
        assert (match.affected, match.module_level) == ([], [name])
        assert match.mentions["at"] == [f"{name}:{2 + page}"]

    @pytest.mark.parametrize(
        "line",
        [
            "const other = { save: () => 2, send: 1 };",
            "const save = (save) => 2;",
            "const save = (\n  a) => 2; // save",
            "const other = { kind: 1, save() { return save2(); } };",
        ],
    )
    def test_a_declaration_is_no_use(self, tmp_path: Path, line: str) -> None:
        graph = _build(tmp_path, {"app.ts": f"export function x() {{}}\n{line}\n"})
        assert "save" not in graph.metadata["mentions"]


@pytest.mark.parametrize("own", [True, False])
def test_unknown_object_in_a_page(tmp_path: Path, own: bool) -> None:
    """As for any `x.save()`: no edge where the page has a `save` of its own."""
    code = 'import api from "./b.js";\n'
    code += "function save() {}\n" if own else 'import { save } from "./b.js";\n'
    code += "function go() { api.save(); }\n"
    page = f'<script type="module">\n{code}</script>\n'
    api = "export function save() {}\nexport default make();\n"
    graph = _build(tmp_path, {"b.js": api, "index.html": page})
    assert _used(graph, "index.html") == (set() if own else {"b.save"})
    if own:
        assert _impact(graph, "index.html.save").status == "unknown"


def test_types_without_semicolons_take_no_time(tmp_path: Path) -> None:
    path = tmp_path / "g.ts"
    path.write_text("declare function g(api: any): { a: string }\n" * 5000)
    start = time.perf_counter()
    TypeScriptParser().parse_file(path, "", Path("g.ts"))
    assert time.perf_counter() - start < 4


# HC-AI | ticket: FDD-TOOL-CODEMAP
@pytest.mark.parametrize(
    "code",
    [
        "export const page = `\n" + "some text, a = 1\n" * 8000 + "`;\n",
        "export const a = f(b)\n" * 8000,
        "export const a =" + "\n" * 40000 + "1, b = 2;\n",
        "export const " + "a = f(b),\n" * 8000 + "c = 1;\n",
        "export const {" + "a: b = 1,\n" * 8000 + "} = c;\n",
    ],
    ids=["template", "statements", "blank lines", "variables", "pattern"],
)
def test_what_a_large_file_exports_takes_no_time(tmp_path: Path, code: str) -> None:
    """The first three once took a time that grew with the square of the size."""
    path = tmp_path / "all.ts"
    path.write_text(f'export * from "./b";\n{code}', encoding="utf-8")
    start = time.process_time()
    TypeScriptParser().parse_file(path, "", Path("all.ts"))
    assert time.process_time() - start < 5
