# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-103: functions of a script that are handed on instead of called.

    <button onClick={save}>        rows.map(save)        useQuery({ queryFn: api.load })

Three questions: is the code that names the function its user, is a word that means
something else left alone, and does ``impact`` go on to say that the list may be
incomplete wherever the function can go on to some other place.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from codebase_map.config import Config
from codebase_map.graph.builder import GraphBuilder
from codebase_map.graph.impact import ImpactAnalyzer, NodeImpact
from codebase_map.graph.models import Graph

A = "export function save(x?: any) {\n  return 1;\n}\n"
A += "export const api = { save, open() {} };\n"
CARD = "export interface Card { a: 1 }\nexport function Card() {}\n"
HEAD = "import { save, api } from './a';\nimport { Card } from './card';\n"


def build(root: Path, files: dict[str, str], use_cache: bool = False) -> Graph:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return GraphBuilder(Config.auto_detect(root), use_cache=use_cache).build()


def impact(graph: Graph, node_id: str) -> NodeImpact:
    return ImpactAnalyzer(graph).report(node_id).matches[0]


def codes(match: NodeImpact) -> list[str]:
    return [reason.code for reason in match.reasons]


def users(graph: Graph, node_id: str, path: str = "k.tsx") -> list[str]:
    """What uses the function in one file; the file itself for top-level code."""
    found = [
        edge.source
        for edge in graph.edges
        if edge.target == node_id and graph.nodes[edge.source].file_path == path
    ]
    uses = graph.metadata["files"][path].get("calls", ())
    return sorted({*found, *([path] if node_id in uses else [])})


def ask(root: Path, code: str, name: str = "a.save") -> tuple[list[str], bool]:
    """(users in the function `go`, or in the file; if the place stays a doubt)"""
    files = {"a.ts": A, "card.ts": CARD, "k.tsx": f"{HEAD}{code}\n"}
    graph = build(root, files)
    places = impact(graph, name).mentions["at"]
    return users(graph, name), any(place.startswith("k.tsx") for place in places)


def in_go(code: str) -> str:
    return f"export function* go(on, x, rows, el, p, fail) {{\n  {code}\n}}"


# The page, or a method of the language, runs the function here
RUN_HERE = [
    "return <button onClick={save}>x</button>;",
    "return <form action={save} />;",
    "return <input\n    ref={ save }\n  />;",
    "rows.map(save);",
    "rows?.filter( save );",
    "a.b().then(save).catch(fail);",
    "p.then(save, fail);",
    "rows\n    .sort(save)\n    .x();",
    "setTimeout(save, 10);",
    "window.setTimeout(save);",
    'el.addEventListener("a,b", save);',
    "el.addEventListener(name(1, 2), save, true);",
]
# It can go on from here to anywhere
HANDED_ON = [
    "return <my-el onFoo={save} />;",
    "return <Button onClick={save} />;",
    "return <motion.div onClick={save} />;",
    "return <button onClick={on ? save : null} />;",
    "return <button onClick={save || null} />;",
    "return <button onClick={save as any} />;",
    "return <button onClick={() => save} />;",
    "return <button {...{ onClick: save }} />;",
    "return <p>{save}</p>;",
    "rows.map(on ? save : fail);",
    "rows.map(save || fail);",
    "rows.map([save]);",
    "rows.map(...[save]);",
    "rows.map(run(save));",
    "rows.map(run, save);",
    "_.map(rows, save);",
    "map(save);",
    "p.then(run, save);",
    "clock.setTimeout(save);",
    "setTimeout(10, save);",
    "el.addEventListener(save, fail);",
    "run(save);",
    "run(1, save, 2);",
    "run(save!);",
    "run<Card>(save);",
    "run({ queryFn: save });",
    'run({ "queryFn": save, b: 1 });',
    "run({ [x]: save });",
    "run({ x, save });",
    "run({ a: { b: [save] } });",
    "run({ a: on ? 1 : save });",
    "run([save, 1]);",
    'new Map<string, any>([["a", save]]);',
    "return save;",
    "return on ? x : p ? 1 : save;",
    "return { save };",
    "return x ?? save;",
    "return on && save;",
    "const h = save;",
    "const h: () => void = save, k = 1;",
    "let h; h ||= save;",
    "x.y = save;",
    "const { a = save } = x;",
    "const t = on ? { a: save } : { a: fail };",
    "save.bind(null);",
    "for (const f of [save, fail]) f();",
    "switch (x) { case 1: return save; }",
    "(save || fail)(1);",
    "run((0, save));",
    "yield save;",
    "run(api.save);",
    "run({ a: api.save });",
    "return <button onClick={api.save} />;",
    "rows.map(api.save);",
    "const h = on ? api.save : null;",
]
# The word is there, the function is not
NO_VALUE = [
    "return <p>save, (save) [save] or save</p>;",
    'return <p title="save">x = save;</p>;',
    "return <save onClick={fail} />;",
    "return <Foo save={fail} />;",
    "run(api.save.x);",
    "run(api[save]);",
    "run(x.save);",
    "run(this.save);",
    "run({ save: 1 });",
    "run({ x, save: fail });",
    "run(typeof save);",
    "if (save) fail();",
    "if (x === save) fail();",
    "while (x && save) fail();",
    "save ? fail() : 1;",
    "save && fail();",
    "x instanceof save;",
    '"a" in save;',
    "save: for (;;) {}",
    "switch (x) { case save: fail(); }",
    "run(\"save\", 'save', /save/, `save`);",
    "// run(save)",
    "/* run(save) */ fail();",
    "type T = typeof save;",
    "save = 1;",
    "const { save } = x; run(save);",
    "const { a: save } = x; run(save);",
    "const [save] = x; run(save);",
    "rows.map((save) => run(save));",
    "rows.map(({ save }) => run(save));",
    "function f(save) { run(save); }",
    "try {} catch (save) { run(save); }",
    "for (const save of rows) run(save);",
]
# `Card` is a type here; a function of the same name is another thing
TYPES = [
    "const a: Card = x;",
    "const a: [Card, B] = x;",
    "const a: { b: Card, c: Card } = x;",
    "let a: Card, b: Card = x;",
    "const a: Map<string, [Card]> = x;",
    "const a: Map<string, Card, B> = x;",
    "const a: (b: Card, c: Card) => Card = x;",
    "const a = (b: number, c?: Card): Card => b;",
    "const a = ({ b }: { b: Card }, [c]: [Card]) => b;",
    "function f(a: Card, b: [Card], c: { d: Card }): Card { return a; }",
    "function f(): { a: Card } { return a; }",
    "function f<T = Card, U = [Card], V = Card>(a: T) {}",
    "type A = [Card, B];",
    "type A = { a: Card, b: [Card] };",
    "type A = T extends B ? { a: Card } : [Card];",
    "type A = T extends B ? X : T extends C ? Card : Card;",
    "type A =\n    | { a: Card }\n    | { b: [Card] };",
    "interface A { a: Card; b: Card, c(): Card; d: [Card]; e?: Card }",
    "class A { a: Card; b: [Card]; c?: Card = 1; }",
    "class A { x = on ? 1 : 2\n    a: Card\n    b: Card }",
    "class A { constructor(private a: Card, b: Card) {} }",
    "const a = x as { a: Card };",
    "const a = x as Map<A, Card, B>;",
    "run<A, Card, B>(1);",
    "run<{ a: Card }>(1);",
    "const a = on ? (b: Card, c: Card) => b : 1;",
    "const a = on ? function (b: Card): Card { return b; } : 1;",
    "const a = on ? 1 : 2\n  let b: { c: Card }",
    "const a = { f(): { x: Card } { return b; }, g: (b: Card): Card => b };",
    "let a: (() => Card)[] = x;",
]


class TestPlaces:
    @pytest.mark.parametrize("code", RUN_HERE)
    def test_the_function_runs_here(self, tmp_path: Path, code: str) -> None:
        assert ask(tmp_path, in_go(code)) == (["k.go"], False)

    @pytest.mark.parametrize("code", HANDED_ON)
    def test_the_function_goes_on(self, tmp_path: Path, code: str) -> None:
        assert ask(tmp_path, in_go(code)) == (["k.go"], True)

    @pytest.mark.parametrize("code", NO_VALUE)
    def test_the_word_is_something_else(self, tmp_path: Path, code: str) -> None:
        assert ask(tmp_path, in_go(code))[0] == []

    @pytest.mark.parametrize("code", TYPES)
    def test_a_type(self, tmp_path: Path, code: str) -> None:
        assert ask(tmp_path, in_go(code), "card.Card")[0] == []

    @pytest.mark.parametrize(
        "code",
        [
            "export { save };",
            "export { save as default };",
            "export { save } from './a';",
            "module.exports = { save, all: save };",
        ],
    )
    def test_passing_it_on_is_no_use(self, tmp_path: Path, code: str) -> None:
        assert ask(tmp_path, code)[0] == []

    def test_a_class_stays_as_it_is(self, tmp_path: Path) -> None:
        files = {
            "a.ts": "export class Store {}\n",
            "k.tsx": "import { Store } from './a';\nregister(Store);\n",
        }
        graph = build(tmp_path, files)
        assert users(graph, "a.Store") == []
        assert impact(graph, "a.Store").mentions["at"] == ["k.tsx:2"]


class TestUser:
    @pytest.mark.parametrize(
        ("code", "user"),
        [
            ("run(save);", "k.tsx"),
            ("export const routes = [{ path: '/', run: save }];", "k.tsx"),
            ("app.get('/x', auth, save);", "k.tsx"),
            ("function a() {\n  const b = () => {\n    run(save);\n  };\n}", "k.b"),
            ("function a() {\n  const h = (x) => ({ save });\n}", "k.h"),
            ("function a() {\n  const h = async (x: number) => save;\n}", "k.h"),
            ("class A {\n  b() {\n    run(save);\n  }\n}", "k.A.b"),
            ("const App = {\n  b() {\n    run(save);\n  },\n};", "k.App.b"),
            ("export const Row = memo(() => {\n  run(save);\n});", "k.Row"),
        ],
    )
    def test_the_innermost_function(self, tmp_path: Path, code: str, user: str) -> None:
        assert ask(tmp_path, code) == ([user], True)

    @pytest.mark.parametrize(
        ("source", "code"),
        [
            (A, "import { save as put } from './a';\nrun(put);\n"),
            (
                A.replace("{ save, ", "{ "),
                "import * as all from './a';\nrun(all.save);\n",
            ),
            ("export default function save() {}\n", "import S from './a';\nrun(S);\n"),
            (
                "function save() {}\nmodule.exports = { save };\n",
                "const { save } = require('./a');\nrun(save);\n",
            ),
            (
                "export const save = debounce(() => go(), 10);\n",
                "import { save } from './a';\nrun(save);\n",
            ),
        ],
    )
    def test_however_it_is_imported(
        self, tmp_path: Path, source: str, code: str
    ) -> None:
        graph = build(tmp_path, {"a.ts": source, "k.tsx": code})
        assert users(graph, "a.save") == ["k.tsx"]
        assert impact(graph, "a.save").may_be_incomplete

    def test_in_the_same_file(self, tmp_path: Path) -> None:
        code = "export function Page() {\n  const save = () => 1;\n"
        code += "  return <button onClick={save} />;\n}\n"
        found = impact(build(tmp_path, {"k.tsx": code}), "k.save")
        assert (found.affected, found.may_be_incomplete) == (["k.Page"], False)

    def test_a_link_and_the_file_note(self, tmp_path: Path) -> None:
        code = f"{HEAD}save();\nrun(save);\nrun(Card);\n"
        graph = build(tmp_path, {"a.ts": A, "card.ts": CARD, "k.tsx": code})
        info = graph.metadata["files"]["k.tsx"]
        assert info["calls"] == ["a.save", "card.Card"]
        assert info["handed"] == ["card.Card"]  # `save` is called as well

    def test_a_function_that_hands_on_itself(self, tmp_path: Path) -> None:
        code = "export function tick() {\n  setTimeout(tick, 10);\n}\n"
        graph = build(tmp_path, {"k.tsx": code})
        assert impact(graph, "k.tick").affected == []


class TestWarningStays:
    """Where a method of the language runs the function, but maybe not that one."""

    @pytest.mark.parametrize(
        "own",
        [
            "export class Grid {\n  map(f) {}\n}\n",
            "export const grid = { map: (f) => keep(f) };\n",
            "export function make() {\n  return { map(f) { keep(f); } };\n}\n",
            "export function make() {\n  const map = keep;\n  return { map };\n}\n",
            "Grid.prototype.map = keep;\n",
            "export const map = wrap(() => 1);\n",
            "Reflect.set(Grid.prototype, 'map', keep);\n",
            "class G<T> {\n  map<F extends (e: T) => void>(f: F): () => void {}\n}\n",
        ],
    )
    def test_the_project_has_a_method_of_the_name(
        self, tmp_path: Path, own: str
    ) -> None:
        code = "import { save } from './a';\nexport function go(rows) {\n"
        files = {"a.ts": A, "grid.ts": own, "k.ts": f"{code}  rows.map(save);\n}}\n"}
        found = impact(build(tmp_path, files), "a.save")
        assert "k.go" in found.affected
        assert "k.ts:3" in found.mentions["at"]

    def test_the_name_can_be_a_whole_module(self, tmp_path: Path) -> None:
        files = {
            "a.js": "function save() {}\nmodule.exports = save;\n",
            "k.tsx": "import * as save from './a';\nexport const x = rows.map(save);\n",
        }
        found = impact(build(tmp_path, files), "a.save")
        assert "k.tsx:2" in found.mentions["at"]

    def test_another_place_on_the_line(self, tmp_path: Path) -> None:
        assert ask(tmp_path, "rows.map(save); keep(save);") == (["k.tsx"], True)


class TestDoubts:
    """One user that hands the function on does not show that there is no other one."""

    USE = "import { save } from './a';\nexport function go(rows) {\n"
    USE += "  rows.map(save);\n}\n"
    FN = "export function save() {}\n"

    def _ask(self, root: Path, files: dict[str, str], name: str = "a.save"):
        return impact(build(root, files), name)

    def test_no_doubt(self, tmp_path: Path) -> None:
        found = self._ask(tmp_path, {"a.ts": self.FN, "k.ts": self.USE})
        assert (found.status, found.affected) == ("affected", ["k.go"])
        assert (codes(found), found.may_be_incomplete) == ([], False)

    @pytest.mark.parametrize(
        ("more", "code"),
        [
            ({"b.ts": "const m = await import('./a');\n"}, "file_loaded_whole"),
            (
                {"b.ts": "import * as m from './a';\nObject.values(m).forEach(run);\n"},
                "file_used_as_value",
            ),
            ({"a.ts": f"{FN}window.save = save;\n"}, None),
        ],
    )
    def test_of_the_file(self, tmp_path: Path, more: dict, code: str | None) -> None:
        found = self._ask(tmp_path, {"a.ts": self.FN, "k.ts": self.USE, **more})
        assert (found.status, "k.go" in found.affected) == ("affected", True)
        assert found.may_be_incomplete
        assert code is None or codes(found) == [code]

    def test_of_a_file_a_framework_calls(self, tmp_path: Path) -> None:
        code = "export function GET() {}\nexport const all = rows.map(GET);\n"
        found = self._ask(tmp_path, {"app/api/route.ts": code}, "app.api.route.GET")
        assert found.module_level == ["app/api/route.ts"]
        assert codes(found) == ["file_not_imported"]

    def test_a_call_ends_the_doubts(self, tmp_path: Path) -> None:
        """As for every function that is called: this is no new answer."""
        files = {
            "a.ts": self.FN,
            "k.ts": self.USE + "export function b() {\n  save();\n}\n",
            "b.ts": "const m = await import('./a');\n",
        }
        assert codes(self._ask(tmp_path, files)) == []

    def test_a_call_through_an_object_is_a_call(self, tmp_path: Path) -> None:
        files = {
            "a.ts": "export const api = { run: save };\nexport function save() {}\n",
            "k.ts": "import { api } from './a';\nexport function b() {\n"
            "  api.run();\n}\n",
            "b.ts": "const m = await import('./a');\n",
        }
        assert codes(self._ask(tmp_path, files)) == []

    def test_a_function_inside_of_a_wrapped_one(self, tmp_path: Path) -> None:
        code = "export const Card = memo(() => {\n  window.go = () => {\n    1;\n"
        code += "  };\n  return null;\n});\n"
        found = self._ask(tmp_path, {"card.tsx": code}, "card.go")
        assert found.affected == ["card.Card"]
        assert "on_window" in codes(found)

    def test_python_answers_as_before(self, tmp_path: Path) -> None:
        files = {
            "a.py": "def save(x):\n    pass\n",
            "k.py": "from a import save\n\n\ndef go(x):\n    return map(save, x)\n",
            "b.py": "import a\n\nfor name in dir(a):\n    getattr(a, name)()\n",
        }
        found = self._ask(tmp_path, files)
        assert (found.status, "k.go" in found.affected) == ("affected", True)
        assert codes(found) == []

    def test_the_text(self, tmp_path: Path) -> None:
        files = {
            "a.ts": self.FN,
            "k.ts": self.USE.replace("rows.map", "keep"),
            "b.ts": "const m = await import('./a');\n",
        }
        text = ImpactAnalyzer(build(tmp_path, files)).report("save").to_text()
        assert text.split("\n") == [
            "[AFFECTED] 1 place depends on 'save'",
            "",
            "=== a.save (a.ts:1) ===",
            "  !! k.go",
            "  There may be more that CBM does not see:",
            "  - a.ts is loaded as a whole, by an import() or a require(), and that"
            " does not say which of its functions are used.",
            "  The list may be incomplete. 'save' is also used at these places, and CBM"
            " cannot tell what they lead to:",
            "  ?? k.ts:3",
        ]


class TestInAPage:
    def test_the_page_uses_it_and_the_place_stays(self, tmp_path: Path) -> None:
        page = "<script>\nfunction save() {}\nfunction go(rows) {\n  rows.map(save);\n"
        page += "}\n</script>\n<script>\nbus.on('x', save);\n</script>\n"
        found = impact(build(tmp_path, {"p.html": page}), "p.html.save")
        assert (found.affected, found.module_level) == (["p.html.go"], ["p.html"])
        assert found.mentions["at"] == ["p.html:4", "p.html:8"]

    def test_the_short_names_of_a_library(self, tmp_path: Path) -> None:
        """`e` of a minified library is not the `e` of the page."""
        library = "/*! lib */!function(t,n){var r=n(t);t.x=r}(this,function(t){"
        library += "return t.map(e),t});" + "var q=1;" * 400
        page = f"<script>\nfunction e() {{}}\ne();\n</script>\n<script>{library}"
        graph = build(tmp_path, {"p.html": f"{page}</script>\n"})
        assert "handed" not in graph.metadata["files"]["p.html"]


class TestWithTheRest:
    FILES = {
        "a.ts": A,
        "card.ts": CARD,
        "k.tsx": HEAD + "export function go(rows) {\n  rows.map(save);\n"
        "  return <Row a={Card} b={api.save} />;\n}\nrun({ save });\n",
        "row.tsx": "import { go } from './k';\nexport const Row = memo(go);\n"
        "export const All = memo(() => <Row on={go} />);\n",
    }

    @staticmethod
    def _content(graph: Graph) -> str:
        data = json.loads(json.dumps(graph.to_dict()))
        for key in ("generated_at", "build_time_ms", "cache_stats"):
            data["metadata"].pop(key, None)
        data.pop("generated_at", None)
        return json.dumps(data, sort_keys=True)

    def test_the_cache_gives_the_same(self, tmp_path: Path) -> None:
        fresh = self._content(build(tmp_path, self.FILES))
        for _ in range(3):  # the first one fills it
            assert self._content(build(tmp_path, {}, use_cache=True)) == fresh

    def test_a_link_says_that_the_function_is_handed_on(self, tmp_path: Path) -> None:
        graph = build(tmp_path, self.FILES)
        found = {(e.source, e.target): e.metadata for e in graph.edges}
        assert found["k.go", "a.save"] == {"via": "value", "handed": True}
        assert found["row.Row", "k.go"] == {"via": "value", "handed": True}


class TestTime:
    @staticmethod
    def _seconds(root: Path, text: str) -> float:
        started = time.perf_counter()
        build(root, {"a.ts": A, "k.tsx": HEAD + text})
        return time.perf_counter() - started

    @pytest.mark.parametrize(
        "text",
        [
            "run(save, { a: save, b: [save] });\n" * 6_000,
            "run(save, { a: save, b: [save] });" * 6_000,
            f"run([{'save, ' * 20_000}1]);\n",
            f"run({'x ? save : ' * 8_000}1);\n",
            f"run({'{ a: [' * 3_000}save{'] }' * 3_000});\n",
            f"const t = {{ {'a: save, ' * 15_000} }};\n",
            f"type T = {{ {'a: save, ' * 15_000} }};\n",
            f"const f = (a) => {{ {'x = a.b ? save : a; ' * 6_000} }};\n",
        ],
    )
    def test_many_places(self, tmp_path: Path, text: str) -> None:
        assert self._seconds(tmp_path, text) < 8
