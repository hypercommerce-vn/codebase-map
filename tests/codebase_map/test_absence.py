# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-103: when a script surely does not define a method or load a file."""

from __future__ import annotations

import time

import pytest

from codebase_map.parsers.absence import TAG, OwnMethods, loaded_in, without_comments

# Places with `map` that make no method of it
NO_METHOD = [
    "rows.map(save);",
    "rows?.map((row) => row.id);",
    "rows.map<Row>(save);",
    "rows\n  .filter(Boolean)\n  .map(save);",
    "rows. map(save);",
    "rows // The rows.\n  .map(save);",
    "// a map: of all rows",
    "  /*\n   * map(fn) { of old }\n   */",
    "{/* map = 1 */}",
    'throw new Error("Could not map the rows: map = 1");',
    "import x from './map/a';",
    "const a = 1; import('./b/map.js');",
    "  <p>\n    Show the map of the town\n  </p>",
    "x.mapped = remap(1); $map = 1; map$ = 1;",
]
# ... and those that make one, or may
A_METHOD = [
    "class A {\n  kind = 'a'; // What it is.\n  map(fn) {}\n}",
    "const a = {\n  url: '/a', // Where it is.\n  map(fn) {},\n};",
    "class A {\n  n = 1.\n  map(fn) {}\n}",
    "rows.\n  map(save);",  # it is none, but the line before could be a comment
    "class A {\n  map(fn) {}\n}",
    "class A {\n  map (fn) {}\n}",
    "class A {\n  map /* a */ (fn) {}\n}",
    "class A {\n  map(fn: (a: A) => B): () => void {}\n}",
    "class A {\n  map<U extends Record<string, Array<U>>>(fn: (a: A) => U): U[] {}\n}",
    "class A<T> {\n  map<F extends (e: T) => void>(fn: F): this {}\n}",
    "class A {\n  map(\n    // " + "x" * 5000 + "\n    fn,\n  ) {}\n}",
    "class A {\n  'map'(fn) {}\n}",
    'class A {\n  ["map"](fn) {}\n}',
    "const M = 'map';\nclass A {\n  [M](fn) {}\n}",
    "const M = `map`;",
    "class A {\n  public readonly map?: Fn = keep;\n}",
    "class A {\n  @action map = keep;\n}",
    "class A {\n  static async *map(fn) {}\n}",
    "class A {\n  get map() { return keep; }\n}",
    "Reflect.set(proto, 'map', keep);",
    "['map', 'filter'].forEach((m) => { A.prototype[m] = keep; });",
    "'map filter'.split(' ').forEach(add);",
    "const NAMES = 'filter|map|sort';",
    "a.map = keep;",
    "a.map ||= keep;",
    "a['map'] = keep;",
    "function map(fn) {}",
    "const { map } = lib;",
    "import { map } from './m';",
    "import { keep as map } from './m';",
    "import map from './m';",
    "return { ...a, map };",
    "return { map: keep };",
    "return { a: 1, map: function (fn) {} };",
    "const a = { ...map(1) };",
    "<Rows map={keep} />",
    "interface A {\n  map(fn: F): void;\n}",
    # what looks like a comment or a string, and is none
    "const a = /'/; const b = { map: keep }; const c = /'/;",
    "const url = `\n/*\n`;\na.map = keep;\n/* b */",
    "const a = /[//]/; a.map = keep;",
    "  <p>it's</p>; a.map = keep; b = 'a';",
]

RUNS_ALONE = [
    "setTimeout(save, 1);",
    "window.setTimeout(save, 1);",
    "const a = setTimeout(() => {\n  1;\n}, 1);",
    "setTimeout(() => {\n  run(a, (b) => c(b));\n}, 1);\nif (a) {\n}",
    "let a: ReturnType<typeof setTimeout>;",
    "// setTimeout = 1",
]
OWN_TIMER = [
    "function setTimeout(fn) {}",
    "const setTimeout = keep;",
    "import { setTimeout } from 'timers/promises';",
    "import { sleep as setTimeout } from './a';",
    "window.setTimeout = keep;",
    "Object.assign(window, { setTimeout(fn) {} });",
    "Object.assign(window, {\n  setTimeout(fn: Fn): void {},\n});",
    "Object.assign(window, {\n  setTimeout(fn: () => void, ms = go(1)): number {},\n});",
    "vi.spyOn(window, 'setTimeout');",
    "function go(setTimeout) {}",
]


class TestOwnMethods:
    @pytest.mark.parametrize("code", NO_METHOD)
    def test_none(self, code: str) -> None:
        assert "map" not in OwnMethods([code])

    @pytest.mark.parametrize("code", A_METHOD)
    def test_one(self, code: str) -> None:
        assert "map" in OwnMethods(["", code])

    @pytest.mark.parametrize("code", RUNS_ALONE)
    def test_the_timer_of_the_page(self, code: str) -> None:
        assert "setTimeout" not in OwnMethods([code])

    @pytest.mark.parametrize("code", OWN_TIMER)
    def test_another_timer(self, code: str) -> None:
        assert "setTimeout" in OwnMethods([code])

    def test_try_and_catch(self) -> None:
        code = "try {\n  if (a) { b(); }\n} catch (e) {\n} finally {\n}\n"
        code += "try { a(); }\ncatch { b(); }\nx.then(a).catch(b).finally(c);\n"
        own = OwnMethods([code])
        assert not [n for n in ("then", "catch", "finally") if n in own]

    @pytest.mark.parametrize("name", ["then", "catch", "finally"])
    def test_a_promise_of_its_own(self, name: str) -> None:
        code = (
            f"class A {{\n  a() {{ try {{ }} catch (e) {{ }} }}\n  {name}(fn) {{}}\n}}"
        )
        assert name in OwnMethods([code])

    def test_a_script_that_was_not_searched(self) -> None:
        own = OwnMethods(None)
        assert "map" in own and "setTimeout" in own
        assert TAG not in own  # the page runs what `<button onClick>` gets


CLEAR = {
    "import('./a');": ["./a"],
    "import(\n  // a\n  './a' /* b */,\n);": ["./a"],
    "import(`./a`, { with: { type: 'json' } });": ["./a"],
    "import('./a?v=1'); require('#b/c');": ["./a", "#b/c"],
    "type A = import('./a').A;": ["./a"],
    "function require(id) {}": [],
    "// import(path)": [],
    "log('how to import(path)');": [],
    "important(path); $require(path);": [],
}
UNCLEAR = [
    "import(path)",
    "import (path)",
    "require(path)",
    "require?.(path)",
    "module.require(path)",
    "import(/* @vite-ignore */ path)",
    "import(\n  // a\n  path\n)",
    "import(/* a */ `./${name}`)",
    "import('./' + name)",
    "import('./a'.replace('a', name))",
    "import('./\\u0061')",
    "import((path))",
    "import.meta.glob(['./*.ts', './b/*.ts'])",
    "require.context(folder, true)",
]


class TestLoadedIn:
    @pytest.mark.parametrize("code", list(CLEAR))
    def test_clear(self, code: str) -> None:
        assert loaded_in(code) == (CLEAR[code], [], True)

    @pytest.mark.parametrize("code", UNCLEAR)
    def test_any_file(self, code: str) -> None:
        assert not loaded_in(f"import('./x');\n{code};\n").is_clear

    def test_folders(self) -> None:
        code = "import.meta.glob<A>('./a/*.ts', { eager: true });\n"
        code += "require.context('./b', true, /x/);\n"
        assert loaded_in(code) == ([], ["./a/*.ts", "./b"], True)


SHAPES = {
    "calls": "a.map(b);",
    "words": "map map ",
    "strings": "f('a map: b', \"c\");",
    "quotes": "'\"",
    "tries": "try{a()}catch(e){b()}",
    "catches": "catch(e) ",
    "comment starts": "\n/*",
    "comments": "\n/* `a` */ // b",
    "slashes": "/",
    "loads": "import(/* a */'./b');",
    "open loads": "log('import(a) ');",
    "spaces": " ",
    "openings": "{ \n",
    "lines": "  a map: 1 // map\n",
}


class TestTime:
    @pytest.mark.parametrize("shape", list(SHAPES))
    def test_grows_with_the_size(self, shape: str) -> None:
        def seconds(size: int) -> float:
            text = SHAPES[shape] * (size // len(SHAPES[shape]))
            start = time.process_time()
            without_comments(text)
            loaded_in(text)
            own = OwnMethods([text])
            for name in ("map", "catch", "setTimeout"):
                assert (name in own) in (True, False)
            return time.process_time() - start

        assert seconds(800_000) < 9 * seconds(200_000) + 0.3
