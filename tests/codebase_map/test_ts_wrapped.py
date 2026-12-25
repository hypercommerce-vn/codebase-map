# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-103: functions that a wrapper makes at the top level of a script.

    export const Card = memo(() => { load(); return null; });
    const Page = lazy(() => import("./Page"));

Without a node for `Card`, `impact load` named the file and called that all, and
whoever uses `Card` was missing. Most tests here ask one of two things: is the user
found, and does ``impact`` still say so when it cannot know.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from codebase_map.config import Config
from codebase_map.features import Feature, FeatureMap, FeatureStore
from codebase_map.graph.builder import GraphBuilder
from codebase_map.graph.impact import ImpactAnalyzer, NodeImpact
from codebase_map.graph.models import Graph
from codebase_map.parsers.typescript_parser import TypeScriptParser

LOAD = "export function load(x?: any) {\n  return 1;\n}\n"
FROM_A = "import { load } from './a';\n"
CARD = FROM_A + "export const Card = memo(() => {\n  load();\n  return null;\n});\n"


def build(root: Path, files: dict[str, str], use_cache: bool = False) -> Graph:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return GraphBuilder(Config.auto_detect(root), use_cache=use_cache).build()


def impact(graph: Graph, node_id: str) -> NodeImpact:
    return ImpactAnalyzer(graph).report(node_id).matches[0]


def links(graph: Graph) -> set[tuple[str, str]]:
    nodes = graph.nodes
    return {(e.source, e.target) for e in graph.edges if e.target in nodes}


def wrapped(graph: Graph) -> set[str]:
    return {n.name for n in graph.nodes.values() if "wrapped" in n.metadata}


def calls_of(graph: Graph, path: str) -> list[str]:
    return graph.metadata["files"][path].get("calls", [])


class TestWhatIsANode:
    @pytest.mark.parametrize(
        "code",
        [
            "const X = memo(() => { load(); });",
            "const X = memo<Props>(() => load())",
            "export const X = debounce(function () { load(); }, 10);",
            "var X = memo(async function* named() { load(); });",
            "const X: React.FC<{ a: string }> = memo(() => load());",
            "const X: Fn<\n  A,\n  B\n> = memo(() => load());",
            "const X:\n  | A\n  | B = memo(() => load());",
            "const X: (a: A) => void = memo(() => load());",
            "const X = memo(() => load()) as unknown as Fn<A, B>;",
            "const X = memo(() => load()) satisfies Fn;",
            "const X = memo(() => load())!;",
            "const X = await make(() => load());",
            "const X = memo((() => load()) as any);",
            "const X = memo(forwardRef<A, B>((p, r) => load()), isEqual);",
            "const X = create<State>()(devtools(persist((set) => load())));",
            "const X = new Router().get('/', () => load());",
            "const X = connect((state) => load(state))(Foo);",
            "const X = lib['memo'](() => load());",
            "const X = (0, lib.memo)(() => load());",
            "const X = a?.b?.(() => load());",
            "const X = memo(\n  // text (\n  () => load() // )\n);",
            "const X = server({ a: 'b' })\n  // text\n  .check((d) => d)\n"
            "  .handler(async () => load());",
            "const X = memo(({ a = f(1) }: P): E => { load(); return <b>it's</b>; });",
            "const X = pipe(map((x) => load(x)));",
            "const X = wrap('a => b', () => load());",
            "const a = { b: 1, c: [1, 2] }, X = memo(() => load());",
            "const X = memo((x) => {" + "\n  load(x);" * 200 + "\n});",
        ],
    )
    def test_made_by_a_wrapper(self, tmp_path: Path, code: str) -> None:
        text = f"{FROM_A}{code}\nfunction after() {{}}\n"
        graph = build(tmp_path, {"a.ts": LOAD, "k.tsx": text})
        assert wrapped(graph) == {"X"}
        node = graph.nodes["k.X"]
        # all of the statement
        assert (node.line_start, node.line_end) == (2, 2 + code.count("\n"))
        assert ("k.X", "a.load") in links(graph)
        # the wrapper may run the function at once, so the file is a user as before
        assert calls_of(graph, "k.tsx") == ["a.load"]
        assert "k.after" in graph.nodes

    @pytest.mark.parametrize(
        "code",
        [
            "const X = rows.map((r) => load(r));",
            "const X = _.filter(rows, (r) => load(r));",
            "const X = Array.from(rows, (r) => load(r));",
            "const X = sum(rows.map((r) => load(r)));",
            "const X = import('./x').then((m) => load(m));",
            "const X = z.string().refine((v) => load(v));",
            "const X = setTimeout(() => load(), 1);",
            "const X = new Foo(() => load());",
            "const X = make(new Foo(() => load()));",
            "const X = (function () { return load(); })();",
            "const X = styled.div`a ${() => load()}`;",
            "const X = styled.div.attrs((p) => load(p))`a`;",
            "const X = vi.fn(() => load());",
            "const X = jest.fn().mockImplementation(() => load());",
            "const X = make(() => load()).length;",
            "const X = make(() => load()) + 1;",
            "const X = make(() => load()) === 2;",
            "const X = { a: memo(() => load()) };",
            "const X = 'memo(() => load())';",
            "// const X = memo(() => load());",
            "/*\nconst X = memo(() => load());\n*/",
            "const text = `\nconst X = memo(() => load());\n`;",
            "if (on) {\n  const X = memo(() => load());\n}",
            "const total = sum(rows);",
            "const { X } = make(() => load());",
        ],
    )
    def test_not_a_function(self, tmp_path: Path, code: str) -> None:
        graph = build(tmp_path, {"a.ts": LOAD, "k.tsx": f"{FROM_A}{code}\n"})
        assert set(graph.nodes) == {"a.load"}

    def test_what_is_inside_belongs_to_it(self, tmp_path: Path) -> None:
        code = (
            FROM_A + "export const Card = memo(({ id }) => {\n"
            "  const save = () => {\n    load(id);\n  };\n"
            "  const api = {\n    stop() { save(); },\n  };\n"
            "  return <Row onClick={save} />;\n});\n"
            "function Row() {}\n"
        )
        graph = build(tmp_path, {"a.ts": LOAD, "k.tsx": code})
        assert links(graph) >= {
            ("k.Card", "k.save"),
            ("k.Card", "k.api.stop"),
            ("k.Card", "k.Row"),
            ("k.save", "a.load"),
        }
        assert impact(graph, "a.load").affected == ["k.Card", "k.api.stop", "k.save"]

    def test_two_in_one_statement(self, tmp_path: Path) -> None:
        code = (
            FROM_A + "export const A = memo(() => load()), B = memo(() => {\n"
            "  const go = () => load();\n});\n"
        )
        graph = build(tmp_path, {"a.ts": LOAD, "k.ts": code})
        assert links(graph) == {
            ("k.A", "a.load"),
            ("k.B", "k.go"),
            ("k.go", "a.load"),
        }
        assert all(graph.nodes[i].metadata["exported"] for i in ("k.A", "k.B"))

    def test_a_node_that_is_there_already_stays(self, tmp_path: Path) -> None:
        """The function inside has the id that the variable would get."""
        code = "const Card = memo(\n  function Card() {\n    load();\n  }\n);\n"
        graph = build(tmp_path, {"a.ts": LOAD, "k.tsx": FROM_A + code})
        assert wrapped(graph) == set()
        assert graph.nodes["k.Card"].line_start == 3

    @pytest.mark.parametrize("names", [("card.js", "card.tsx"), ("card.tsx", "card.x")])
    def test_a_file_with_the_same_ids(self, tmp_path: Path, names) -> None:
        first, second = names[0], names[1].replace(".x", ".js")
        plain, made = (
            "export function Card() {}\n",
            "export const Card = memo(() => 1);",
        )
        if first.endswith(".tsx"):
            files = {"card.ts": made, "card.tsx": plain}
        else:
            files = {first: plain, second: made}
        graph = build(tmp_path, files)
        assert "wrapped" not in graph.nodes["card.Card"].metadata


class TestUsers:
    """Whoever uses the variable is found like the user of any other function."""

    @pytest.mark.parametrize(
        "app",
        [
            "import { Card } from './k';\nexport function App() {\n  Card();\n}\n",
            "import { Card } from './k';\nexport const App = () => <Card />;\n",
            "import { Card as C } from './k';\nexport function App() {\n  C();\n}\n",
            "import C from './k';\nexport function App() {\n  return <C />;\n}\n",
            "import * as k from './k';\nexport function App() {\n  k.Card();\n}\n",
            "import { Card } from './index';\nexport function App() {\n  Card();\n}\n",
            "import { Out } from './index';\nexport function App() {\n  Out();\n}\n",
            "const { Card } = require('./k');\nfunction App() {\n  Card();\n}\n",
            "import { Card } from '@/k';\nexport function App() {\n  Card();\n}\n",
            "import { Card } from './k';\nexport const App = memo(() => <Card />);\n",
        ],
    )
    def test_from_another_file(self, tmp_path: Path, app: str) -> None:
        index = "export { Card, Card as Out } from './k';\n"
        files = {"a.ts": LOAD, "k.tsx": CARD + "export default Card;\n"}
        graph = build(tmp_path, {**files, "index.ts": index, "App.tsx": app})
        assert impact(graph, "k.Card").affected == ["App.App"]
        found = impact(graph, "a.load")
        assert found.affected == ["App.App", "k.Card"]
        assert found.module_level == ["k.tsx"]

    @pytest.mark.parametrize(
        ("made", "app"),
        [
            ("export { Card as Other };", "import { Other } from './k';"),
            ("module.exports = { Card };", "const { Card: Other } = require('./k');"),
            ("module.exports = Card;", "const Other = require('./k');"),
            ("exports.Card = Card;", "const { Card: Other } = require('./k');"),
        ],
    )
    def test_exported_on_its_own(self, tmp_path: Path, made: str, app: str) -> None:
        files = {
            "k.js": f"const Card = memo(() => 1);\n{made}\n",
            "app.js": f"{app}\nfunction app() {{\n  Other();\n}}\n",
        }
        assert impact(build(tmp_path, files), "k.Card").affected == ["app.app"]

    def test_in_an_object(self, tmp_path: Path) -> None:
        files = {
            "k.ts": "const get = cache(() => 1);\nexport const api = { get };\n",
            "app.ts": "import { api } from './k';\nexport function app() {\n"
            "  api.get();\n}\n",
        }
        assert ("app.app", "k.get") in links(build(tmp_path, files))

    def test_in_the_same_file(self, tmp_path: Path) -> None:
        code = (
            "const get = cache(() => 1);\nexport function app() {\n  get();\n}\nget();"
        )
        graph = build(tmp_path, {"k.ts": code})
        found = impact(graph, "k.get")
        assert (found.affected, found.module_level) == (["k.app"], ["k.ts"])
        assert not found.may_be_incomplete

    def test_through_files_that_import_each_other(self, tmp_path: Path) -> None:
        files = {
            "a.ts": LOAD,
            "b.tsx": FROM_A + "import { C } from './c';\n"
            "export const B = memo(() => {\n  load();\n  return <C />;\n});\n",
            "c.tsx": "import { B } from './b';\nexport const C = memo(() => <B />);\n",
        }
        assert links(build(tmp_path, files)) == {
            ("b.B", "a.load"),
            ("b.B", "c.C"),
            ("c.C", "b.B"),
        }


class TestFunctionThatIsNamed:
    """`memo(Base)`: a node, if `Base` surely is a function."""

    @pytest.mark.parametrize(
        ("code", "target"),
        [
            ("function Base() {}\nexport const X = memo(Base);", "k.Base"),
            ("export const X = React.memo(Base);\nconst Base = () => 1;", "k.Base"),
            ("import { load } from './a';\nconst X = withAuth(load);", "a.load"),
            ("import { load as l } from './a';\nconst X = auth()(l);", "a.load"),
            ("import l from './b';\nconst X = memo(l as any);", "b.Own"),
            ("import { again } from './b';\nconst X = memo(again, 1);", "a.load"),
            ("import { Own } from './b';\nconst X = memo(Own, (a, b) => 1);", "b.Own"),
            ("class Base extends Component {}\nconst X = connect(s)(Base);", "k.Base"),
            ("function Base() {}\nconst X = memo(withA(Base));", "k.Base"),
            ("const Base = memo(() => 1);\nconst X = withA(Base);", "k.Base"),
        ],
    )
    def test_a_sure_one(self, tmp_path: Path, code: str, target: str) -> None:
        other = (
            "export function Own() {}\nexport default Own;\n"
            "export { load as again } from './a';\n"
        )
        graph = build(tmp_path, {"a.ts": LOAD, "b.ts": other, "k.tsx": code + "\n"})
        assert ("k.X", target) in links(graph)
        edge = next(e for e in graph.edges if e.source == "k.X" and e.target == target)
        assert edge.metadata["via"] == "value"
        # the wrapper may hand it on to something else as well
        assert impact(graph, target).may_be_incomplete

    @pytest.mark.parametrize(
        "code",
        [
            "const rows = [1];\nconst X = sum(rows);",
            "import { rows } from './b';\nconst X = sum(rows);",
            "import { Card } from 'some-package';\nconst X = memo(Card);",
            "import { load } from 'some-package';\nconst X = memo(load);",
            "import type { load } from './a';\nconst X = memo(load);",
            "const X = memo(load);",
            "const X = memo(X);",
            "const X = memo(Y);\nconst Y = memo(X);",
            "import { load } from './a';\nconst X = rows.map(load);",
            "import { load } from './a';\nconst X = memo({ load });",
            "import * as a from './a';\nconst X = memo(a);",
            # another `inner` than the one that `memo` gets
            "function go() {\n  function inner() {}\n}\nconst X = memo(inner);",
        ],
    )
    def test_any_other_one(self, tmp_path: Path, code: str) -> None:
        files = {"a.ts": LOAD, "b.ts": "export const rows = [1];\n", "k.ts": code}
        assert wrapped(build(tmp_path, files)) == set()

    def test_one_made_of_another_one(self, tmp_path: Path) -> None:
        """In any order, and with the users of the last one."""
        files = {
            "a.ts": LOAD,
            "d.tsx": "import C from './c';\nexport const D = () => <C />;\n",
            "c.tsx": "import { B } from './b';\nconst C = withC(B);\n"
            "export default C;\n",
            "b.tsx": FROM_A + "export const B = withB(load);\n",
        }
        graph = build(tmp_path, files)
        assert links(graph) == {("d.D", "c.C"), ("c.C", "b.B"), ("b.B", "a.load")}
        assert impact(graph, "a.load").affected == ["b.B", "c.C", "d.D"]

    def test_the_calls_in_it(self, tmp_path: Path) -> None:
        code = "function Base() {}\nconst X = withOptions(Base, load());\n"
        graph = build(tmp_path, {"a.ts": LOAD, "k.ts": FROM_A + code})
        assert links(graph) == {("k.X", "k.Base"), ("k.X", "a.load")}
        assert calls_of(graph, "k.ts") == ["a.load"]

    def test_the_default_export_has_another_name(self, tmp_path: Path) -> None:
        """`Table` was linked to `Table` before, by its name. That link stays."""
        files = {
            "k.tsx": "function Table() {}\nconst Rows = memo(Table);\n"
            "export default Rows;\n",
            "app.tsx": "import Table from './k';\nexport function App() {\n"
            "  return <Table />;\n}\nexport function other() {\n  show(Table);\n}\n",
        }
        graph = build(tmp_path, files)
        assert links(graph) >= {("app.App", "k.Table"), ("app.App", "k.Rows")}
        assert impact(graph, "k.Rows").mentions["at"] == ["app.tsx:6"]
        assert "app.tsx:6" in impact(graph, "k.Table").mentions["at"]


PAGE = "export function Page() {}\nexport default Page;\n"


class TestLoadedLate:
    @pytest.mark.parametrize(
        "code",
        [
            "lazy(() => import('./Page'));",
            "lazy(() => import(/* webpackChunkName: 'x' */ './Page'));",
            "lazy(async () => {\n  return import('./Page');\n});",
            "lazy(() => import('./Page').then((m) => ({ default: m.Page })));",
            "lazy(() =>\n  import('./Page').then((m) => ({\n    default: m.Page,\n"
            "  })),\n);",
            "lazy(() => import('./Page').then(({ Page }) => ({ default: Page })));",
            "lazy(() => import('./Page').then((m) => { return {default: m.Page} }));",
            "dynamic(() => import('./Page').then((m) => m.Page), { ssr: false });",
            "dynamic(() => import('./Page').then((m) => m.Page as FC<P>));",
            "dynamic(() => import('./Page').then((m) => m.default).catch(retry));",
            "dynamic<Props>(() => import('./Page'), {\n  loading: () => <b>x</b>,\n});",
            "lazyRetry(() => import('@/Page'));",
            "lazy(() => import('~x/Page'));",
            "lazy(() => import('./pages'));",
            "lazy(() => import('./pages').then((m) => ({ default: m.Again })));",
        ],
    )
    def test_the_page_has_its_users(self, tmp_path: Path, code: str) -> None:
        files = {
            "Page.tsx": PAGE,
            "pages/index.ts": "export { default, Page as Again } from '../Page';\n",
            "tsconfig.json": '{"compilerOptions": {"paths": {"~x/*": ["./*"]}}}',
            "App.tsx": f"// http://a.b\nconst Late = {code}\n"
            "export function App() {\n  return <Late />;\n}\n",
        }
        graph = build(tmp_path, files)
        assert ("App.Late", "Page.Page") in links(graph)
        assert impact(graph, "Page.Page").affected == ["App.App", "App.Late"]

    def test_the_page_is_wrapped_too(self, tmp_path: Path) -> None:
        files = {
            "a.ts": LOAD,
            "k.tsx": CARD + "export default Card;\n",
            "App.tsx": "const Late = lazy(() => import('./k'));\n"
            "export const App = () => <Late />;\n",
        }
        found = impact(build(tmp_path, files), "a.load")
        assert found.affected == ["App.App", "App.Late", "k.Card"]

    @pytest.mark.parametrize(
        "code",
        [
            "lazy(() => import('./gone'));",
            "lazy(() => import('./Page').then(pick));",
            "lazy(() => import('./Page').then((m) => ({ default: m.gone })));",
            "lazy(() => import('./Page').then((m) => other.Page));",
            "lazy(() => import('./Page').then((m) => m.Page).then(wrap));",
            "lazy(() => import('./Page').then((m) => ({ default: wrap(m.Page) })));",
            "lazy(() => import('./none'));",
        ],
    )
    def test_no_link_when_it_is_not_clear(self, tmp_path: Path, code: str) -> None:
        """`<Page />` is no use of the function `Page` any more, for the variable has
        that name. So the place where it is loaded has to say it."""
        files = {
            "Page.tsx": PAGE,
            "none.tsx": "function Other() {}\nexport const text = '';\n",
            "own.ts": "import { Page } from './Page';\nexport function own() {\n"
            "  Page();\n}\n",
            "App.tsx": f"const Page = {code}\nexport function App() {{\n"
            "  return <Page />;\n}\n",
        }
        graph = build(tmp_path, files)
        assert {pair for pair in links(graph) if pair[0] == "App.Page"} == set()
        assert ("App.App", "App.Page") in links(graph)
        found = impact(graph, "Page.Page")
        assert found.affected == ["own.own"]
        assert "App.tsx:1" in found.mentions["at"]

    def test_still_loaded_as_a_whole(self, tmp_path: Path) -> None:
        files = {
            "Page.tsx": PAGE + "export function other() {}\n",
            "App.tsx": "const Late = lazy(() => import('./Page'));\n",
        }
        graph = build(tmp_path, files)
        codes = {reason.code for reason in impact(graph, "Page.other").reasons}
        assert codes == {"file_loaded_whole"}


class TestNoSilence:
    """Places where a list would look complete that is not."""

    # another file's `save` reaches `go` by the parameter
    SAVE = "export function save() {}\n"
    CALLER = (
        "import { save } from './a';\nimport { go } from './k';\n"
        "export function start() {\n  save();\n  go(save);\n}\n"
    )

    @pytest.mark.parametrize(
        "go",
        [
            "const save = debounce(() => 1);\n"
            "export function go(save) {\n  save();\n}\n",
            "const save = memo(() => 1);\n"
            "export function go({ save }) {\n  save();\n}\n",
            "const save = memo(() => 1);\n"
            "export function go(x) {\n  const { save } = x;\n  save();\n}\n",
            "import { save } from './m';\nexport function go(save) {\n  save();\n}\n",
            "import { save } from './m';\n"
            "export const go = (rows) => rows.map((save) => save());\n",
            "import { save } from './m';\nexport function go(save) {\n"
            "  return <save />;\n}\n",
        ],
    )
    def test_a_parameter_has_the_name(self, tmp_path: Path, go: str) -> None:
        files = {
            "a.ts": self.SAVE,
            "m.ts": "export const save = memo(() => 1);\n",
            "k.tsx": go,
            "c.ts": self.CALLER,
        }
        graph = build(tmp_path, files)
        assert not {p for p in links(graph) if p[0] == "k.go" and "save" in p[1]}
        found = impact(graph, "a.save")
        assert "c.start" in found.affected
        assert found.may_be_incomplete

    def test_the_function_gets_a_parameter_of_its_name(self, tmp_path: Path) -> None:
        code = "export const save = debounce((save) => {\n  save();\n});\n"
        graph = build(tmp_path, {"a.ts": self.SAVE, "k.ts": code})
        assert links(graph) == set()
        assert "k.ts:2" in impact(graph, "a.save").mentions["at"]

    def test_handed_on_beside_its_statement(self, tmp_path: Path) -> None:
        code = "const X = memo(() => 1); register(X);\nfunction go() {\n  X();\n}\n"
        found = impact(build(tmp_path, {"k.ts": code}), "k.X")
        assert (found.affected, found.mentions["at"]) == (["k.go"], ["k.ts:1"])

    def test_handed_on_next_to_a_use_in_another_one(self, tmp_path: Path) -> None:
        """`Page` uses `Row`. The file only hands it on, and that place stays."""
        code = (
            "const Row = memo(() => 1);\nexport const Page = memo(() => <Row />);\n"
            "register(Row);\n"
        )
        found = impact(build(tmp_path, {"k.tsx": code}), "k.Row")
        assert found.affected == ["k.Page"]
        assert found.module_level == ["k.tsx"]
        assert found.mentions["at"] == ["k.tsx:3"]

    def test_the_wrapper_gets_a_whole_module(self, tmp_path: Path) -> None:
        """The arguments before the function are no parameters of it."""
        files = {
            "api.ts": "export function send() {}\n",
            "k.ts": "import * as api from './api';\n"
            "export const X = wrap(api, () => {\n  return 1;\n});\n",
        }
        codes = {r.code for r in impact(build(tmp_path, files), "api.send").reasons}
        assert "file_used_as_value" in codes

    def test_a_module_that_is_one_wrapped_function(self, tmp_path: Path) -> None:
        files = {
            "auth.js": "const auth = wrap(() => 1);\nfunction helper() {}\n"
            "module.exports = auth;\nmodule.exports.helper = helper;\n",
            "app.js": "const auth = require('./auth');\nuse(auth);\n",
        }
        graph = build(tmp_path, files)
        assert impact(graph, "auth.auth").mentions["at"] == ["app.js:2"]
        assert impact(graph, "auth.helper").status == "unknown"

    @pytest.mark.parametrize("keyword", ["const", "export const"])
    def test_nothing_uses_what_the_wrapper_returns(
        self, tmp_path: Path, keyword: str
    ) -> None:
        """The wrapper has the function, so it can run without another use."""
        files = {
            "a.ts": LOAD,
            "k.ts": FROM_A + f"{keyword} stop = watch(() => {{\n  load();\n}});\n"
            "export const other = 1;\n",
            "b.ts": "import { other } from './k';\nexport const more = other;\n",
        }
        graph = build(tmp_path, files)
        found = impact(graph, "k.stop")
        assert (found.status, found.mentions["at"]) == ("unknown", ["k.ts:2"])
        assert impact(graph, "a.load").may_be_incomplete

    def test_what_export_star_has(self, tmp_path: Path) -> None:
        """A wrapped value that is not exported does not take its place."""
        files = {
            "a.ts": LOAD,
            "k.ts": "export * from './a';\nconst load = memo(() => 1);\n",
            "app.ts": "import { load } from './k';\nexport function app() {\n"
            "  load();\n}\n",
        }
        assert links(build(tmp_path, files)) == {("app.app", "a.load")}

    def test_two_files_that_export_star_has(self, tmp_path: Path) -> None:
        files = {
            "a.ts": LOAD,
            "k.ts": "export const load = memo(() => 1);\n",
            "index.ts": "export * from './a';\nexport * from './k';\n",
            "app.ts": "import * as all from './index';\nexport function app() {\n"
            "  all.load();\n}\n",
        }
        assert ("app.app", "a.load") in links(build(tmp_path, files))


class TestWithTheRest:
    def test_a_change_inside_still_asks_for_a_recheck(self, tmp_path: Path) -> None:
        """`features` follows edges only: the lines stay part of the file's code."""

        def fingerprint(text: str) -> str:
            (tmp_path / "k.ts").write_text(text)
            graph = build(tmp_path, {})
            store = FeatureStore([Feature("f", "F", ["b.ts"])])
            return FeatureMap(store, graph).scopes["f"].fingerprint

        (tmp_path / "b.ts").write_text("import './k';\nexport function b() {}\n")
        text = "export const X = memo(() => {\n  return 1;\n});\n"
        assert fingerprint(text) != fingerprint(text.replace("1", "2"))

    def test_with_a_cache(self, tmp_path: Path) -> None:
        files = {
            "a.ts": LOAD,
            "k.tsx": CARD + "export const Two = memo(load, load());\n",
            "App.tsx": "import { Card, Two } from './k';\n"
            "const Late = lazy(() => import('./k').then((m) => m.Two));\n"
            "export const App = (Card) => <Late a={Card()} b={Two()} />;\n",
        }

        def content(graph: Graph) -> str:
            data = graph.to_dict()
            for key in ("generated_at", "build_time_ms", "cache_stats", "label"):
                data["metadata"].pop(key, None)
            return json.dumps([data["nodes"], data["edges"], data["metadata"]])

        first = content(build(tmp_path, files, use_cache=True))
        again = content(build(tmp_path, {}, use_cache=True))
        assert first == again == content(build(tmp_path, {}))
        # notes for the builder do not get into the map
        for note in ('"at": [0-9]', '"hidden"', '"in_wrapped"', '"receiver"'):
            assert note not in first

    def test_a_doubt_is_not_kept_in_the_cache(self, tmp_path: Path) -> None:
        """Nothing uses `stop` in the first two builds, and `go` does in the third."""
        files = {
            "k.ts": "export const stop = watch(() => {\n  return 1;\n});\n"
            "export const other = 1;\n",
            "b.ts": "import { other } from './k';\nexport const more = other;\n",
        }
        for _ in range(2):  # the second one reads the nodes from the cache
            graph = build(tmp_path, files, use_cache=True)
            assert "named_beside" in graph.nodes["k.stop"].metadata
        use = "import { stop } from './k';\nexport function go() {\n  stop();\n}\n"
        graph = build(tmp_path, {"b.ts": use}, use_cache=True)
        assert "named_beside" not in graph.nodes["k.stop"].metadata

    def test_in_a_page(self, tmp_path: Path) -> None:
        page = (
            "<html><body><button onclick='run()'>x</button>\n<script>\n"
            "const run = debounce(() => {\n  load();\n  rows.map((r) => r.load());\n"
            "}, 10);\n"
            "const both = once(load);\nfunction load() {}\n</script>\n"
            "<script>\nfunction go() {\n  run();\n  both();\n}\n"
            "function late(run) {\n  run();\n}\n</script></body></html>\n"
        )
        graph = build(tmp_path, {"index.html": page})
        assert wrapped(graph) == {"run", "both"}
        assert links(graph) >= {
            ("index.html.run", "index.html.load"),
            ("index.html.both", "index.html.load"),
            ("index.html.go", "index.html.run"),
            ("index.html.go", "index.html.both"),
        }
        assert graph.nodes["index.html.run"].line_start == 3
        assert calls_of(graph, "index.html") == ["index.html.load"]
        assert "index.html:1" in impact(graph, "index.html.run").mentions["at"]

    def test_two_scripts_of_a_page_with_one_name(self, tmp_path: Path) -> None:
        page = (
            "<script>\nconst run = debounce(() => {\n  const g = () => load();\n});\n"
            "</script>\n<script>\nfunction run() {}\nfunction load() {}\n</script>\n"
        )
        graph = build(tmp_path, {"index.html": page})
        assert graph.nodes["index.html.run"].line_start == 7
        assert links(graph) == {("index.html.g", "index.html.load")}


# HC-AI | ticket: FDD-TOOL-CODEMAP
ONE = "export const x{i} = memo(() => {{ load(); const g{i} = () => x{i}(); }});"
SIZES = {
    "own name": lambda n: "var save = debounce((save) => save(), 1);\n" * n,
    "many": lambda n: "\n".join(ONE.format(i=i) for i in range(n)),
    "many on one line": lambda n: "".join(ONE.format(i=i) for i in range(n)),
    "in one statement": lambda n: "const "
    + ",".join(f"x{i}=memo(()=>load({i}))" for i in range(n)),
    "one long": lambda n: "const x = memo(() => {\n"
    + "\n".join(f"  const g{i} = () => load({i});" for i in range(n))
    + "\n});",
    "nested": lambda n: "const x = " + "memo(" * n + "() => load()" + ")" * n,
    "a chain": lambda n: "const x = a()" + "\n  .use((c) => load(c))" * n,
    "made of each other": lambda n: "function b0() {}\n"
    + "\n".join(f"const b{i + 1} = memo(b{i});" for i in range(n)),
}


# Everything that can load the page besides `lazy`, and does not say what it uses
ALSO_LOADED = {
    "await import": "const m = await import('./page');\nm.default();\n",
    "its default": "const { default: P } = await import('./page');\nP();\n",
    "on the next line": "const m = await import(\n  './page'\n);\nm.default();\n",
    "with a comment": "const m = await import(/* a */ './page');\nm.default();\n",
    "then": "import('./page').then((m) => m.default());\n",
    "require": "const P = require('./page').default;\nP();\n",
    "namespace": "import * as ns from './page';\nns.default();\n",
    "route object": "export const routes = [{ lazy: () => import('./page') }];\n",
    "other wrapper": "const Q = retry(() => import('./page'));\nQ();\n",
    "body": "const Q = lazy(async () => {\n  const m = await import('./page');\n"
    "  return m;\n});\n",
    "template": "const get = (k) => import(`./${k}`);\n",
    "any path": "const get = (path) => import(path);\n",
    "joined path": "const get = (k) => import('./' + k);\n",
    "path after a comment": "const get = (p) => import(/* @vite-ignore */ p);\n",
    "path after a line": "const get = (p) => import(\n  // the page's\n  p\n);\n",
    "template after a comment": "const f = (k) => import(/* 'x' */ `./${k}`);\n",
    "escaped path": "const m = await import('./p\\u0061ge');\n",
    "chosen path": "const m = await import(on ? './a' : './b');\n",
    "method of another": "loader.require(name);\n",
    "unknown folder": "const pages = import.meta.glob('#x/*.tsx');\n",
    "folder, out and in again": "const pages = import.meta.glob('../up/*.tsx');\n",
    "out and in again": "const m = await import('../up/page');\n",
    "query": "const m = await import('./page?v=1');\nm.default();\n",
    "query of an alias": "const m = await import('#x/page?v=1');\n",
    "deferred": "import defer * as ns from './page';\nns.default();\n",
    "file name": "export default [route('/', 'page.tsx')];\n",
    "glob": "const pages = import.meta.glob('./*.tsx');\n",
    "unknown alias": "import P from '#x/page';\nP();\n",
}


class TestLoadedLateAndAlso:
    """`lazy` shows one user of the page. It ends the doubt about the others only
    where nothing else loads the file."""

    PAGE = "export default function Page() {\n  return 1;\n}\n"
    APP = "const P = lazy(() => import('./page'));\n"
    APP += "export function App() {\n  return <P />;\n}\n"

    def _codes(self, root: Path, files: dict[str, str]) -> list[str]:
        graph = build(root, {"page.tsx": self.PAGE, "app.tsx": self.APP, **files})
        found = impact(graph, "page.Page")
        assert found.status == "affected"
        assert {"app.App", "app.P"} <= set(found.affected)
        assert found.may_be_incomplete == bool(found.reasons)
        return [reason.code for reason in found.reasons]

    @pytest.mark.parametrize(
        "files",
        [
            {},
            {"b.tsx": "const Q = dynamic(() => import('./page'), { ssr: false });\n"},
            {"b.tsx": "import P from './page';\n"},
            {"b.ts": "log('page', './pages', 'a/page/b');\n// how to import(path)\n"},
            {"b.ts": "function require(id) {}\nrequire(/* a */ `./x`, 1);\n"},
            {"b.ts": "const text = 'how to import(path)';\n"},
            {"app.tsx": "import { lazy } from 'react';\n" + APP},
            {
                "app.tsx": "import * as R from 'react';\n"
                + APP.replace("lazy", "R.lazy")
            },
        ],
    )
    def test_nothing_else_does(self, tmp_path: Path, files: dict[str, str]) -> None:
        assert self._codes(tmp_path, files) == []

    @pytest.mark.parametrize("how", ALSO_LOADED)
    def test_something_else_does(self, tmp_path: Path, how: str) -> None:
        files = {"b.tsx": ALSO_LOADED[how]}
        assert self._codes(tmp_path, files)

    @pytest.mark.parametrize(
        "start",
        [
            "import { lazy } from './own';\n",
            "const lazy = (load) => load().then(keep);\n",
            "function lazy(load) {\n  return load().then(keep);\n}\n",
        ],
    )
    def test_a_lazy_of_the_project(self, tmp_path: Path, start: str) -> None:
        own = "export function lazy(load) {\n  return load().then(keep);\n}\n"
        files = {"app.tsx": start + self.APP, "own.ts": own}
        graph = build(tmp_path, {"page.tsx": self.PAGE, **files})
        assert "file_loaded_whole" in [
            reason.code for reason in impact(graph, "page.Page").reasons
        ]

    @pytest.mark.parametrize("call", ["this.lazy(", "api.lazy(", "lazy(1, "])
    def test_another_call_of_the_name(self, tmp_path: Path, call: str) -> None:
        files = {"app.tsx": self.APP.replace("lazy(", call)}
        assert self._codes(tmp_path, files) == ["file_loaded_whole"]

    def test_a_script_that_cannot_be_read(self, tmp_path: Path) -> None:
        """It may load the page, and no answer may depend on that it does not."""
        big = "<!-- -->\n" * 300_000
        assert self._codes(tmp_path, {"b.vue": big}) == ["file_loaded_whole"]

    def test_in_a_file_that_is_not_read(self, tmp_path: Path) -> None:
        text = "<script>\nexport default { p: () => import('./page') };\n</script>\n"
        assert self._codes(tmp_path, {"b.vue": text}) == ["file_loaded_whole"]

    def test_in_a_file_of_a_framework(self, tmp_path: Path) -> None:
        """Next.js calls it too, by where the file is."""
        files = {
            "app/shop/page.tsx": self.PAGE,
            "m.tsx": self.APP.replace("./page", "./app/shop/page"),
        }
        found = impact(build(tmp_path, files), "app.shop.page.Page")
        assert [reason.code for reason in found.reasons] == ["entry_point"]

    def test_what_it_takes_is_not_the_default(self, tmp_path: Path) -> None:
        page = "export function Page() {}\nexport function other() {}\n"
        late = "lazy(() => import('./page').then((m) => ({ default: m.Page })));\n"
        files = {"page.tsx": page, "app.tsx": f"const P = {late}"}
        graph = build(tmp_path, files)
        found = impact(graph, "page.Page")
        assert [reason.code for reason in found.reasons] == ["mentioned"]
        [reason] = impact(graph, "page.other").reasons
        assert reason.code == "file_loaded_whole"

    @pytest.mark.parametrize("loads", [True, False])
    def test_a_file_that_passes_it_on(self, tmp_path: Path, loads: bool) -> None:
        late = "lazy(() => import('./page').then((m) => ({ default: m.Page })));\n"
        files = {
            "page.tsx": "export function Page() {}\n",
            "app.tsx": f"const P = {late}",
            "b.ts": "export * from './page';\n",
            "c.ts": "export * from './b';\n",
            "d.ts": "const m = await import('./c');\n" if loads else "log(1);\n",
        }
        found = impact(build(tmp_path, files), "page.Page")
        codes = {reason.code for reason in found.reasons}
        assert ("file_loaded_whole" in codes) == loads

    def test_a_static_import_as_before(self, tmp_path: Path) -> None:
        files = {
            "page.tsx": self.PAGE,
            "app.tsx": "import P from './page';\nexport const App = () => <P />;\n",
            "b.ts": "const m = await import('./page');\n",
        }
        assert impact(build(tmp_path, files), "page.Page").reasons == []


class TestValueThatIsNoFunction:
    """`const db = createClient(config)` is looked at, and then is no node."""

    MADE = [
        "const cfg = { a: 1 };\nconst db = createClient(cfg);\n",
        "import { cfg } from 'lib';\nconst db = memo(cfg);\n",
        "const db = memo(gone);\n",
    ]
    EXPORTS = [
        "",
        "module.exports = { db };\n",
        "module.exports = Object.freeze({ db });\n",
        "module.exports = on ? { db } : {};\n",
        "module.exports = db;\n",
        "exports.db = db;\n",
        "Object.assign(module.exports, { db });\n",
        "export default { db };\n",
        "export default db;\n",
        "export { db };\n",
        "export { db as store };\n",
        "export { db } from './z';\n",
        "window.db = db;\n",
    ]
    USES = [
        "import { db } from './db';\nconst store = memo(db);\n",
        "const { db } = require('./db');\nconst store = makeStore(db);\n",
        "import store from './db';\nrun(store, store.db);\nstore.db();\n",
        "import * as all from './db';\nconst g = memo(() => all.db());\n",
        "const P = lazy(() => import('./db').then((m) => ({ default: m.db })));\n",
    ]

    @pytest.mark.parametrize("use", USES)
    @pytest.mark.parametrize("export", EXPORTS)
    def test_every_way_to_name_it(self, tmp_path: Path, export: str, use: str) -> None:
        for number, made in enumerate(self.MADE):
            files = {"db.js": made + export, "app.js": use}
            graph = build(tmp_path / str(number), files)
            assert "db.db" not in graph.nodes
            assert all(edge.target != "db.db" for edge in graph.edges)


class TestTime:
    @pytest.mark.parametrize("shape", list(SIZES))
    def test_grows_with_the_size(self, tmp_path: Path, shape: str) -> None:
        def seconds(n: int) -> float:
            folder = tmp_path / str(n)
            folder.mkdir()
            files = {"a.ts": LOAD, "k.ts": f"{FROM_A}{SIZES[shape](n)}\n"}
            start = time.process_time()
            build(folder, files)
            return time.process_time() - start

        assert seconds(4000) < 9 * seconds(1000) + 0.3

    def test_the_search_for_tickets(self) -> None:
        line = 'const a = "' + "iVBOR//A" * 150_000 + '"; // ticket: FDD-APP-7'
        start = time.process_time()
        found = TypeScriptParser()._extract_fdd([line, "x // y"])
        assert found == {1: "FDD-APP-7"}
        assert time.process_time() - start < 2

    @pytest.mark.parametrize(
        ("line", "ticket"),
        [
            ("// ticket: FDD-APP-7", "FDD-APP-7"),
            ("save(); //fdd : fdd-app-x1 and ticket: FDD-B-2", "FDD-APP-X1"),
            ("ticket: FDD-APP-7 // no", ""),
            ("ticket: FDD-A-1 // http://b.c ticket: FDD-B-2", "FDD-B-2"),
            ("/ ticket: FDD-APP-7", ""),
            ("// ticket: APP-7", ""),
        ],
    )
    def test_the_tickets_that_are_found(self, line: str, ticket: str) -> None:
        found = TypeScriptParser()._extract_fdd([line])
        assert found == ({1: ticket} if ticket else {})
