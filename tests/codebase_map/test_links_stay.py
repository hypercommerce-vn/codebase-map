# HC-AI | ticket: FDD-TOOL-CODEMAP
"""A link to the method of an object is one more link, it replaces none.

    import { save } from "./s";
    app.save();          // whatever `app` is, `save` of this file may be meant

`save` can get into `app` in ways that CBM does not see. `features` follows edges
only, so a link that is taken away can leave a criterion verified after the
function behind it has changed.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from codebase_map.config import Config, SourceConfig
from codebase_map.features import EVIDENCE_KINDS, FeatureMap, FeatureStore
from codebase_map.graph.builder import GraphBuilder
from codebase_map.graph.impact import ImpactAnalyzer, NodeImpact
from codebase_map.graph.models import Graph

SAVE = "export function save() { return 1; }\n"
OWN = SAVE + "function real() {}\n"
GO = "export function go() { app.save(); }\n"
PKG = 'import app from "pkg";\n'
FROM_S = 'import { save } from "./s";\n'

# `go` of c.ts calls app.save(), and CBM cannot be sure that this is not `save`
CASES: dict[str, dict[str, str]] = {
    "plugin file": {
        "s.ts": SAVE,
        "plugin.ts": FROM_S
        + "export function install(app: any) { app.save = save; }\n",
        "main.ts": PKG + 'import { install } from "./plugin";\ninstall(app);\n',
        "c.ts": PKG + FROM_S + GO,
    },
    "plugin commonjs": {
        "s.js": "function save() { return 1; }\nmodule.exports = { save };\n",
        "plugin.js": 'const { save } = require("./s");\n'
        "module.exports = (app) => { app.save = save; };\n",
        "main.js": 'const app = require("pkg");\nrequire("./plugin")(app);\n',
        "c.js": 'const app = require("pkg");\nconst { save } = require("./s");\n'
        "function go() { app.save(); }\n",
    },
    "options in another file": {
        "s.ts": SAVE,
        "opts.ts": FROM_S + "export const opts = { save };\n",
        "main.ts": PKG + 'import { opts } from "./opts";\napp.extend(opts);\n',
        "c.ts": PKG + FROM_S + GO,
    },
    "passed on by a file": {
        "s.ts": SAVE,
        "app.ts": 'export { default } from "pkg";\n',
        "main.ts": 'import app from "./app";\n' + FROM_S + "app.mixin({ save });\n",
        "c.ts": PKG + FROM_S + GO,
    },
    "namespace as a value": {
        "s.ts": SAVE,
        "main.ts": PKG + 'import * as helpers from "./s";\napp.mixin(helpers);\n',
        "c.ts": PKG + FROM_S + GO,
    },
    "spread of a module": {
        "s.ts": SAVE,
        "main.ts": PKG + 'import * as all from "./s";\napp.use({ ...all });\n',
        "c.ts": PKG + FROM_S + GO,
    },
    "module passed on": {
        "s.ts": SAVE,
        "h.ts": 'export * as helpers from "./s";\n',
        "main.ts": PKG + 'import { helpers } from "./h";\napp.mixin(helpers);\n',
        "c.ts": PKG + FROM_S + GO,
    },
    "require as a value": {
        "s.js": "function save() { return 1; }\nexports.save = save;\n",
        "main.js": 'const app = require("pkg");\napp.mixin(require("./s"));\n',
        "c.js": 'const app = require("pkg");\nconst { save } = require("./s");\n'
        "function go() { app.save(); }\n",
    },
    "class field and bind": {
        "s.ts": SAVE,
        "k.ts": FROM_S + "export class K { run = save.bind(null); }\n",
        "c.ts": PKG + FROM_S + GO,
    },
    "renamed": {
        "s.ts": SAVE,
        "main.ts": PKG + 'import { save as put } from "./s";\napp.save = put;\n',
        "c.ts": PKG + FROM_S + GO,
    },
    "renamed on export": {
        "s.ts": "function save() { return 1; }\nexport { save, save as put };\n",
        "plugin.ts": 'import { put } from "./s";\n'
        "export const install = (a: any) => { a.save = put; };\n",
        "c.ts": PKG + FROM_S + GO,
    },
    "put in a package here": {"c.ts": PKG + SAVE + "app.save = save;\n" + GO},
    "alias that is not found": {"c.ts": 'import app from "@/app";\n' + SAVE + GO},
    "file that is not found": {"c.ts": 'import app from "./gone";\n' + SAVE + GO},
    # an object of the project that has a `save` of its own
    "this.save = save": {
        "c.ts": OWN
        + "const app: any = { save: real, init() { this.save = save; } };\n"
        + GO
    },
    "mix(app, { save })": {
        "c.ts": OWN + "const app: any = { save: real };\nmix(app, { save });\n" + GO
    },
    "alias": {
        "c.ts": OWN
        + "const app: any = { save: real };\nconst z = app; z.save = save;\n"
        + GO
    },
    "quoted key wins": {
        "c.ts": OWN + 'const app: any = { save: real, "save": save };\n' + GO
    },
    "changed in another file": {
        "s.ts": SAVE,
        "inst.ts": FROM_S + "export function inst(a: any) { a.save = save; }\n",
        "c.ts": 'import { inst } from "./inst";\n'
        + FROM_S
        + "function real() {}\nconst app: any = { save: real };\ninst(app);\n"
        + GO,
    },
    "imported object, changed there": {
        "s.ts": SAVE,
        "a.ts": FROM_S + "function real() {}\n"
        "export const app: any = { save: real, init() { this.save = save; } };\n",
        "c.ts": 'import { app } from "./a";\n' + FROM_S + GO,
    },
    "imported object with a method": {
        "s.ts": SAVE,
        "a.ts": "export const app = { save() {} };\n",
        "c.ts": 'import { app } from "./a";\n' + FROM_S + GO,
    },
    "conditional return type": {
        "a.ts": "export const app = { save() {} };\n",
        "c.ts": 'import { app } from "./a";\n' + SAVE + "const t = { save };\n"
        "export function go(app: any): X extends { a: 1 } ? Y : Z {\n"
        "  return app.save();\n}\n",
    },
    # an object that CBM does not read
    "default { save }": {
        "s.ts": SAVE + "export default { save };\n",
        "c.ts": 'import app, { save } from "./s";\n' + GO,
    },
    "defineApi({ save })": {
        "s.ts": SAVE + "export const app = defineApi({ save });\n",
        "c.ts": 'import { app, save } from "./s";\n' + GO,
    },
    "quoted key": {
        "s.ts": SAVE + 'export const app = { "save": save };\n',
        "c.ts": 'import { app, save } from "./s";\n' + GO,
    },
    "exports.app = { save }": {
        "s.js": "function save() { return 1; }\nexports.save = save;\n"
        "exports.app = { save };\n",
        "c.js": 'const { app, save } = require("./s");\n'
        "function go() { app.save(); }\n",
    },
    "default { save } of a third file": {
        "s.ts": SAVE,
        "b.ts": FROM_S + "export default { save };\n",
        "c.ts": 'import app from "./b";\n' + FROM_S + GO,
    },
    "put in an imported object": {
        "b.ts": "export const app = {};\n",
        "c.ts": 'import { app } from "./b";\n' + SAVE + "app.save = save;\n" + GO,
    },
    # this one is known
    "const app = { save }": {
        "s.ts": SAVE + "export const app = { save };\n",
        "c.ts": 'import { app } from "./s";\n' + GO,
    },
}


def _build(root: Path, files: dict[str, str]) -> Graph:
    for name, text in files.items():
        (root / name).write_text(text, encoding="utf-8")
    sources = [SourceConfig(path=".", language=x) for x in ("typescript", "html")]
    config = Config(project="p", sources=sources, project_root=root)
    return GraphBuilder(config, use_cache=False).build()


@pytest.mark.parametrize("case", CASES)
def test_a_change_behind_the_call_is_seen(tmp_path: Path, case: str) -> None:
    """`go` calls `save`, which calls `inner`; a change in either one counts."""
    files = CASES[case]
    [home] = [name for name, text in files.items() if "{ return 1; }" in text]
    text = files[home].replace("{ return 1; }", "{ return inner(); }")
    text += "function inner() { return 1; }\n"
    graph = _build(tmp_path, {**files, home: text})
    analyzer = ImpactAnalyzer(graph)
    for changed in ("save", "inner"):
        [match] = analyzer.report(f"{home[0]}.{changed}").matches
        assert match.status == "affected" and "c.go" in match.affected

    store = FeatureStore()
    store.upsert_feature("orders", "Orders", ["c.go"])
    criterion = store.add_criterion("orders", "it saves")
    fingerprint = FeatureMap(store, graph).scopes["orders"].fingerprint
    store.record_evidence(criterion.id, EVIDENCE_KINDS[0], "ok", fingerprint)
    assert FeatureMap(store, graph).status("orders", criterion) == "verified"
    after = _build(tmp_path, {home: text.replace("return 1;", "return 2;")})
    assert FeatureMap(store, after).status("orders", criterion) == "needs_recheck"


PAGE = """<script>
function put() {}
const App = { save: put, load() {} };
function save() { App.save(); form.save(); App.load(); }
</script>
<script type="module">
import { app } from "./a.js";
import { stop } from "./b.js";
app.save(); app.stop(); stop();
</script>
"""


@pytest.mark.parametrize("case", [*CASES, "page"])
def test_links_are_only_added(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    files = CASES.get(case) or {
        "a.js": "export const app = { save() {}, stop: x };\n",
        "b.js": "export function stop() {}\n",
        "i.html": PAGE,
    }
    graph = _build(tmp_path, files)
    monkeypatch.setattr(GraphBuilder, "_link_object_calls", lambda self: None)
    before = _build(tmp_path, files)
    now = [edge.to_dict() for edge in graph.edges]
    assert all(edge.to_dict() in now for edge in before.edges)
    for path, info in before.metadata["files"].items():
        called = graph.metadata["files"][path].get("calls", ())
        assert set(info.get("calls", ())) <= set(called)


# HC-AI | ticket: FDD-TOOL-CODEMAP
# A link from `hook` reports `hook`. It says nothing about the `o.save` of a function
# inside it, of a method next to it, or of any other function on the same line.
API = "export const api = {\n  save() { return 1; },\n};\n"
HOOK = "export function hook(o) {\n  api.save();\n  %s\n}\n"
CLASS = "export class K {\n  x = api.save();\n  %s\n}\n"
OPEN = {
    "arrow function": HOOK % "const run = () => {\n    o.save();\n  };",
    "function": HOOK % "function run() { o.save(); }",
    "same object": HOOK % "const run = () => { const a = api; a.save(); };",
    "own name": HOOK % "const run = () => { const { save } = o; save(); };",
    "by index": HOOK % "const run = () => { o['save'](); };",
    "handed on": HOOK % "const run = () => { go(o.save); };",
    "default value": HOOK % "const run = (put = o.save) => { put(); };",
    "third level": HOOK
    % "function mid() {\n    api.save();\n    const run = () => o.save();\n  }",
    "object inside": HOOK % "const run = {\n    go() { o.save(); },\n  };",
    "class inside": HOOK % "class L {\n    go() {\n      o.save();\n    }\n  }",
    "method": CLASS % "go(o) {\n    o.save();\n  }",
    "method that hands on": CLASS % "go(o) { run(o.save); }",
    "getter": CLASS % "get go() {\n    return this.o.save;\n  }",
    "getter of a route": "@Controller()\n"
    + CLASS % "get go() {\n    return this.o.save;\n  }",
    "decorator": CLASS % "@On(o.save)\n  go() { return 1; }",
    "two on a line": "export const App = "
    "{ a() { api.save(); }, b(o) { o.save(); } };\n",
    "two on a line, other order": "export const App = "
    "{ b(o) { o.save(); }, a() { api.save(); } };\n",
    "two arrows on a line": "export const a = () => api.save(), b = (o) => o.save();\n",
    "next to a function": "export const App = { a: () => api.save(), b: o.save };\n",
    "by index next to one": "export const App = "
    "{ a: () => api.save(), b: o['save'] };\n",
    "called next to one": "export const App = { a: () => api.save(), b: o.save() };\n",
}
KNOWN = {
    "inner function": HOOK % "const run = () => {\n    api.save();\n  };",
    "only the inner one": "export function hook() {\n  const run = () => {\n"
    "    api.save();\n  };\n  return run;\n}\n",
    "method": CLASS % "go() { api.save(); }",
    "method that ends with its class": "export class K {\n  go() {\n"
    "    return api.save(); } }\n",
    "class field": CLASS % "",
    "same function": HOOK % "return o.save;",
    "same inner function": HOOK % "const run = () => { api.save(); return o.save; };",
    "only the class inside": "export function hook() {\n  class L {\n    go() {\n"
    "      api.save();\n    }\n  }\n  return L;\n}\n",
    "two on a line": "export const App = "
    "{ a: () => api.save(), b: () => api.save() };\n",
}


@pytest.mark.parametrize(
    ("first", "at"), [("", []), ("const { save } = o;", ["k.ts:3", "k.ts:4"])]
)
def test_an_inner_function_that_calls_itself(
    tmp_path: Path, first: str, at: list[str]
) -> None:
    code = "export function hook(o) {\n  const save = () => {\n"
    code += f"    {first}\n    save();\n  }};\n  save();\n}}\n"
    graph = _build(tmp_path, {"a.ts": API, "k.ts": code})
    [match] = ImpactAnalyzer(graph).report("a.api.save").matches
    assert match.mentions["at"] == at


def test_an_inner_method_that_calls_what_it_is_given(tmp_path: Path) -> None:
    """`save()` in the method `save` is the parameter, no call of itself."""
    code = "export function hook(save) {\n  api.save();\n  const o = {\n"
    code += "    save() {\n      save();\n    },\n  };\n  return o;\n}\n"
    files = {"a.ts": API, "k.ts": 'import { api } from "./a";\n' + code}
    [match] = ImpactAnalyzer(_build(tmp_path, files)).report("a.api.save").matches
    assert "k.ts:6" in match.mentions["at"]


def test_a_recursion_that_another_class_can_take_over(tmp_path: Path) -> None:
    """`self.visit()` in `Walker.visit` runs the `visit` of a subclass."""
    code = "class Walker:\n    def visit(self, node):\n        self.visit(node.next)\n"
    (tmp_path / "a.py").write_text(code, encoding="utf-8")
    code = "from a import Walker\nclass Printer(Walker):\n"
    code += "    def visit(self, node):\n        return node\n"
    (tmp_path / "k.py").write_text(code, encoding="utf-8")
    graph = GraphBuilder(Config.auto_detect(tmp_path), use_cache=False).build()
    assert graph.metadata["mentions"]["visit"]["at"] == ["a.py:3"]


def _impact_of_save(root: Path, code: str, place: str) -> NodeImpact:
    files = {"a.ts": API, "k.ts": 'import { api } from "./a";\n' + code}
    if place == "same file":
        files = {"k.ts": API + code}
    elif place == "page":
        page = (API + code).replace("export ", "")
        files = {"k.html": f"<script>\n{page}</script>\n"}
    graph = _build(root, files)
    [node_id] = [i for i in graph.nodes if i.endswith("api.save")]
    [match] = ImpactAnalyzer(graph).report(node_id).matches
    return match


@pytest.mark.parametrize("place", ["import", "same file", "page"])
@pytest.mark.parametrize("case", OPEN)
def test_a_link_does_not_explain_another_function(
    tmp_path: Path, case: str, place: str
) -> None:
    match = _impact_of_save(tmp_path, OPEN[case], place)
    assert match.status == "affected"
    assert match.may_be_incomplete and match.mentions["at"]


@pytest.mark.parametrize("place", ["import", "same file", "page"])
@pytest.mark.parametrize("case", KNOWN)
def test_a_link_explains_its_own_function(
    tmp_path: Path, case: str, place: str
) -> None:
    match = _impact_of_save(tmp_path, KNOWN[case], place)
    assert match.status == "affected"
    assert not match.may_be_incomplete


@pytest.mark.parametrize(
    "code",
    [
        "def hook(o):\n    save()\n    def run():\n        o.save()\n    return run\n",
        "class K:\n    x = save()\n    def go(self, o):\n        run(o.save)\n",
    ],
)
def test_the_same_in_python(tmp_path: Path, code: str) -> None:
    (tmp_path / "a.py").write_text("def save():\n    return 1\n", encoding="utf-8")
    (tmp_path / "k.py").write_text(f"from a import save\n{code}", encoding="utf-8")
    graph = GraphBuilder(Config.auto_detect(tmp_path), use_cache=False).build()
    [match] = ImpactAnalyzer(graph).report("a.save").matches
    assert match.status == "affected" and match.may_be_incomplete


@pytest.mark.parametrize(
    "code",
    [
        "export const o = { %s };\n"
        % ", ".join(f"f{i}: () => api.save()" for i in range(1500)),
        "export function go() { %s }\n" % ("api.save(); " * 8000),
    ],
    ids=["functions", "calls"],
)
def test_a_long_line_takes_no_time(tmp_path: Path, code: str) -> None:
    """In a minified file; both once took a time that grew with the square of n."""
    start = time.process_time()
    match = _impact_of_save(tmp_path, code, "import")
    assert time.process_time() - start < 6
    assert match.status == "affected" and not match.may_be_incomplete
