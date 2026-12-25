# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-102: ``impact`` says "affected", "none_found" or "unknown".

"none_found" is what a person reads as "go ahead", so most tests here are about
when it must not be given. The others keep it reachable: a tool that answers
"unknown" to everything is no better than one that says "[OK]" to everything.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from pathlib import Path

import pytest

from codebase_map.cli import main
from codebase_map.config import Config, SourceConfig
from codebase_map.features import FeatureStore, compute_impact, format_impact_text
from codebase_map.graph.builder import GraphBuilder
from codebase_map.graph.impact import ImpactReport, NodeImpact
from codebase_map.graph.mentions import _RENAMED, MAX_PLACES
from codebase_map.graph.models import Graph
from codebase_map.graph.query import QueryEngine

# What nobody may read when CBM has no ground for it
REASSURING = ("[OK]", "safe", "an toàn", "No impact")


def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def build(root: Path, use_cache: bool = False) -> Graph:
    config = Config.auto_detect(root)
    return GraphBuilder(config, use_cache=use_cache).build()


def ask(root: Path, files: dict[str, str], query: str) -> ImpactReport:
    return QueryEngine(build(write(root, files))).impact_report(query)


def codes_of(match: NodeImpact) -> set[str]:
    return {reason.code for reason in match.reasons}


def codes(report: ImpactReport) -> set[str]:
    reasons = [*report.reasons, *(r for m in report.matches for r in m.reasons)]
    return {reason.code for reason in reasons}


def places(report: ImpactReport) -> list[str]:
    return [place for match in report.matches for place in match.mentions["at"]]


def assert_not_reassuring(report: ImpactReport) -> None:
    text = report.to_text()
    assert report.status in ("unknown", "affected")
    if (
        report.matches and not report.approximate
    ):  # also where the code that names it is shown
        assert report.may_be_incomplete
    assert not [word for word in REASSURING if word in text], text


class TestNoneFound:
    """The answer that has to be earned, and has to stay reachable."""

    TS = {
        "app.ts": 'import { used } from "./lib"\nused()\n',
        "lib.ts": "export function used() {}\n\nexport function dead() {}\n",
    }

    def test_dead_function_in_an_imported_typescript_file(self, tmp_path) -> None:
        report = ask(tmp_path, self.TS, "dead")
        assert report.status == "none_found"
        text = report.to_text()
        assert "No caller seen" in text
        assert not [word for word in REASSURING if word in text]

    def test_dead_function_in_an_imported_python_file(self, tmp_path) -> None:
        files = {
            "main.py": "from lib import used\n\nused()\n",
            "lib.py": "def used():\n    pass\n\n\ndef dead():\n    pass\n",
        }
        assert ask(tmp_path, files, "dead").status == "none_found"

    @pytest.mark.parametrize(
        "line",
        [
            "module.exports = { used, dead }",
            "module.exports = { used, dead: dead }",
            "module.exports = {\n  used, // not dead\n  dead, // dead soon\n}",
            'module.exports = { used, dead, all: ["a.dead"] }',
            "module.exports = { used }\nexports.dead = dead",
        ],
    )
    def test_dead_function_in_a_required_commonjs_file(self, tmp_path, line) -> None:
        files = {
            "app.js": 'const { used } = require("./lib")\nused()\n',
            "lib.js": f"function used() {{}}\nfunction dead() {{}}\n{line}\n",
        }
        assert ask(tmp_path, files, "dead").status == "none_found"

    @pytest.mark.parametrize(
        "line",
        [
            "export { used, dead }",
            "export { used }\nexport default dead",
            "function other() {}\nexport { used, dead, other as dead }",
        ],
    )
    def test_dead_function_in_an_export_list(self, tmp_path, line) -> None:
        text = f"function used() {{}}\nfunction dead() {{}}\n{line}\n"
        files = {"app.ts": self.TS["app.ts"], "lib.ts": text}
        assert ask(tmp_path, files, "dead").status == "none_found"

    def test_function_that_is_not_exported(self, tmp_path) -> None:
        files = {"page.ts": "function dead() {}\nexport function Page() {}\n"}
        assert ask(tmp_path, files, "dead").status == "none_found"

    @pytest.mark.parametrize(
        "line",
        [
            "// dead() was here",
            "/* dead() */",
            'const label = "a dead end"',
            "const row = { dead: 1 }",
            "const deadline = notdead(1)",
            "/* " * 9 + "\n// dead()",
        ],
    )
    def test_a_line_that_does_not_use_it_is_not_a_mention(self, tmp_path, line) -> None:
        files = {**self.TS, "app.ts": self.TS["app.ts"] + line + "\n"}
        assert ask(tmp_path, files, "dead").status == "none_found"

    @pytest.mark.parametrize(
        "body",
        [
            "    # dead()\n    pass",
            '    """Not dead yet."""',
            "    dead = 1\n    return dead",
            "    return json.dead()",
            '    return {"dead": 1}["dead"]',
            '    return row["dead"] or row.get("dead")',
            "    return Path.dead() or os.path.dead()",
            "    lib = 1\n    return lib",
        ],
    )
    def test_python_lines_that_do_not_use_it(self, tmp_path, body) -> None:
        files = {
            "main.py": "import json\nimport os\nfrom pathlib import Path\n\n"
            f"import lib\n\n\ndef run():\n{body}\n",
            "lib.py": "def dead():\n    pass\n",
        }
        assert ask(tmp_path, files, "dead").status == "none_found"

    def test_recursion_and_plain_decorators_are_not_callers(self, tmp_path) -> None:
        files = {
            "main.py": "import lib\n",
            "lib.py": "class A:\n    @staticmethod\n    def dead(n):\n"
            "        return A.dead(n - 1)\n",
        }
        assert ask(tmp_path, files, "dead").status == "none_found"

    def test_a_method_nobody_calls_in_a_family_of_classes(self, tmp_path) -> None:
        files = {
            "main.py": "from lib import B\n\nB().other()\n",
            "lib.py": "class A:\n    def dead(self):\n        pass\n\n\n"
            "class B(A):\n    def dead(self):\n        return super().dead()\n",
        }
        assert ask(tmp_path, files, "B.dead").status == "none_found"

    @pytest.mark.parametrize(
        "text, name",
        [
            # calls the base class by name; `self.dead()` is what could run B's
            (
                "class A:\n    def dead(self):\n        pass\n\n\n"
                "class B(A):\n    def dead(self):\n        A.dead(self)\n\n\n"
                "class C(B):\n    def dead(self):\n        pass\n",
                "C.dead",
            ),
            (
                "class A:\n    def go(self):\n        getattr(self, 'x')()\n\n"
                "    def dead(self):\n        pass\n",
                "dead",
            ),
        ],
    )
    def test_methods_nothing_else_can_call(self, tmp_path, text, name) -> None:
        files = {"app.py": "import lib\n", "lib.py": text}
        assert ask(tmp_path, files, name).status == "none_found"

    def test_a_class_of_the_same_name_is_not_family(self, tmp_path) -> None:
        run = "    def run(self):\n        pass\n"
        go = "\n    def go(self):\n        self.run()\n"
        files = {
            "one.py": f"class Base:\n{run}",
            "two.py": f"class Base:\n{run}{go}",
            "app.py": f"from one import Base\n\n\nclass Child(Base):\n{run}",
            "main.py": "import app\nimport two\n",
        }
        assert ask(tmp_path, files, "Child.run").status == "none_found"

    def test_a_private_function_of_a_file_nobody_imports(self, tmp_path) -> None:
        files = {"m.py": "def _dead():\n    pass\n"}
        assert ask(tmp_path, files, "_dead").status == "none_found"

    @pytest.mark.parametrize(
        "line",
        [
            'import type { T } from "./lib"',
            'import type { T } from "@x/lib"',
            'import lib from "./lib"\nregister(lib)',  # the default export only
        ],
    )
    def test_an_import_that_does_not_reach_it(self, tmp_path, line) -> None:
        files = {**self.TS, "a.ts": f"{line}\n"}
        files["lib.ts"] += "export default { version: 1 }\n"
        assert ask(tmp_path, files, "dead").status == "none_found"

    def test_a_router_that_is_passed_on_does_not_open_its_helpers(
        self, tmp_path
    ) -> None:
        files = {
            "app.js": 'const users = require("./users")\napp.use(users)\n',
            "users.js": "const router = make()\nfunction dead() {}\n"
            "module.exports = router\n",
        }
        assert ask(tmp_path, files, "dead").status == "none_found"


class TestAffected:
    def test_callers_and_top_level_code(self, tmp_path) -> None:
        files = {
            "app.ts": 'import { b } from "./lib"\nb()\n',
            "lib.ts": "export function a() {}\nexport function b() {\n  a()\n}\n",
        }
        report = ask(tmp_path, files, "a")
        assert report.status == "affected"
        assert report.matches[0].affected == ["lib.b"]
        assert report.matches[0].module_level == ["app.ts"]
        assert "2 places depend on 'a'" in report.to_text()

    def test_unlinked_places_are_added_to_the_list(self, tmp_path) -> None:
        files = {
            "a.tsx": 'import { save } from "./lib"\n'
            "export function A() {\n  save()\n}\n",
            "b.tsx": 'import { save } from "./lib"\nexport function B() {\n'
            "  return <Button onClick={save} />\n}\n",
            "lib.ts": "export function save() {}\n",
        }
        report = ask(tmp_path, files, "save")
        assert report.status == "affected"
        assert report.matches[0].affected == ["a.A", "b.B"]
        assert places(report) == ["b.tsx:3"]
        assert "may be incomplete" in report.to_text()

    def test_a_constructor_is_used_where_the_class_is(self, tmp_path) -> None:
        files = {
            "m.py": "class Box:\n    def __init__(self):\n        pass\n\n\n"
            "def make():\n    return Box()\n"
        }
        report = ask(tmp_path, files, "Box.__init__")
        assert report.status == "affected"
        assert report.matches[0].affected == ["m.make"]

    def test_impact_still_returns_a_list_of_ids(self, tmp_path) -> None:
        graph = build(write(tmp_path, {"m.py": "def a(): pass\ndef b(): a()\n"}))
        assert QueryEngine(graph).impact("a") == ["m.b"]
        assert QueryEngine(graph).impact("nothing") == []


class TestNameIsNotInTheMap:
    FILES = {
        "lib.ts": "export function createCustomer() {}\nexport function login() {}\n",
        "index.html": "<script>function refresh() {}</script>",
        "a.vue": "",
        "b.vue": "",
    }

    def test_unknown_with_close_names_and_what_was_not_read(self, tmp_path) -> None:
        report = ask(tmp_path, self.FILES, "logn")
        assert_not_reassuring(report)
        assert codes(report) == {"not_in_map", "unread_files"}
        assert [s["name"] for s in report.suggestions] == ["login"]
        assert "3 code files CBM did not read (2 .vue, 1 .html)" in report.to_text()

    def test_the_only_close_name_is_used_and_named(self, tmp_path) -> None:
        files = {**self.FILES, "app.ts": "", "use.ts": ""}
        files["use.ts"] = (
            'import { createCustomer } from "./lib"\n'
            "export function go() {\n  createCustomer()\n}\n"
        )
        report = ask(tmp_path, files, "createCust")
        assert report.approximate and report.status == "affected"
        text = report.to_text()
        assert "Nothing is named exactly 'createCust'" in text
        assert "'createCustomer', the only close name" in text

    def test_a_close_name_never_gives_none_found(self, tmp_path) -> None:
        # `refresh` is in the page; `refreshAll` is another function
        files = {
            "index.html": "<script>function refresh() {}</script>",
            "app.ts": 'import { a } from "./lib"\na()\n',
            "lib.ts": "export function a() {}\nexport function refreshAll() {}\n",
        }
        assert ask(tmp_path, files, "refreshAll").status == "none_found"
        report = ask(tmp_path, files, "refresh")
        assert report.approximate
        assert_not_reassuring(report)

    def test_several_close_names_are_only_suggested(self, tmp_path) -> None:
        files = {"m.py": "def save_a(): pass\ndef save_b(): pass\n"}
        report = ask(tmp_path, files, "save_")
        assert_not_reassuring(report)
        assert not report.matches
        assert [s["name"] for s in report.suggestions] == ["save_a", "save_b"]

    def test_a_docstring_is_not_a_name(self, tmp_path) -> None:
        files = {"m.py": 'def a():\n    """Sends the invoice."""\n'}
        report = ask(tmp_path, files, "invoice")
        assert_not_reassuring(report)
        assert not report.matches and not report.suggestions


class TestSeveralFunctionsWithOneName:
    FILES = {
        "a.ts": "export function save() {}\n",
        "b.ts": "export function save() {}\n",
        "app.ts": 'import { save } from "./b"\nimport "./a"\n'
        "export function go() {\n  save()\n}\n",
    }

    def test_each_one_is_reported_with_its_file(self, tmp_path) -> None:
        report = ask(tmp_path, self.FILES, "save")
        by_file = {match.node.file_path: match.status for match in report.matches}
        assert by_file == {"a.ts": "none_found", "b.ts": "affected"}
        assert report.status == "affected"
        text = report.to_text()
        assert "2 functions have this name" in text
        assert "a.ts:1" in text and "b.ts:1" in text

    def test_an_id_picks_one(self, tmp_path) -> None:
        report = ask(tmp_path, self.FILES, "b.save")
        assert [match.node.id for match in report.matches] == ["b.save"]

    @pytest.mark.parametrize(
        "body, line",
        [
            ("def go():\n    one.make()\n    two.t.make()\n", 7),
            ("def go():\n    pass\n\n\none.make()\ntwo.t.make()\n", 10),
            ("one.make()\ntwo.t.make()\n", 6),
            ("def go():\n    one.make()\n    run(two.t.make)\n", 7),
        ],
    )
    def test_a_call_of_one_does_not_explain_a_use_of_the_other(
        self, tmp_path, body, line
    ) -> None:
        files = {
            "one.py": "def make():\n    pass\n",
            "two.py": "class T:\n    def make(self):\n        pass\n\n\nt = T()\n",
            "main.py": f"import one\nimport two\n\n\n{body}",
        }
        report = ask(tmp_path, files, "T.make")
        assert_not_reassuring(report)
        assert f"main.py:{line}" in places(report)

    def test_what_a_class_is_built_on_is_explained(self, tmp_path) -> None:
        files = {
            "one.py": "class Base:\n    pass\n",
            "two.py": "class Base:\n    pass\n",
            "main.py": "import two\nfrom one import Base\n\n\n"
            "class Child(Base):\n    pass\n",
        }
        assert ask(tmp_path, files, "two.Base").status == "none_found"

    def test_a_wrapper_with_the_same_name_does_not_hide_the_call(
        self, tmp_path
    ) -> None:
        files = {
            "api.ts": "export function login() {}\n",
            "form.tsx": 'import * as api from "./api"\nexport function Form() {\n'
            "  function login() {\n    api.login()\n  }\n"
            "  return <button onClick={login} />\n}\n",
        }
        report = ask(tmp_path, files, "login")
        states = {match.node.file_path: match for match in report.matches}
        assert states["api.ts"].status == "affected"
        assert states["api.ts"].may_be_incomplete
        assert "form.tsx:4" in states["api.ts"].mentions["at"]

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # The file calls its own `save`. That says nothing about the last line of `go`,
    # which uses, or may use, the one of api
    OTHER_USES = {
        "handler in a string": (
            'import { x } from "./api.js";',
            """el.innerHTML = '<button onclick="api.save()">';""",
        ),
        "own name in a handler": (
            'import { x } from "./api.js";',
            """el.innerHTML = '<button onclick="save()">';""",
        ),
        "handler in a template": (
            'import { x } from "./api.js";',
            """el.innerHTML = `<button onclick="save()">${x}`;""",
        ),
        "string in the code of a template": (
            'import { x } from "./api.js";',
            """el.innerHTML = `${x ? '<b onclick="save()">' : 1}`;""",
        ),
        "template string": (
            'import * as api from "./api.js";',
            "el.innerHTML = `${api.save()}`;",
        ),
        "template that is none": (
            'import { x } from "./api.js";',
            "fill('${save()}');",
        ),
        "passed on in a template": (
            'import { x } from "./api.js";',
            "el.innerHTML = `${later(save)}`;",
        ),
        "template that writes a template": (
            'import { x } from "./api.js";',
            "code = `\\${save()}`;",
        ),
        "renamed import passed on": (
            'import { save as put } from "./api.js";',
            "later(put);",
        ),
        "renamed import passed on in a template": (
            'import { save as put } from "./api.js";',
            "el.innerHTML = `${later(put)}`;",
        ),
    }

    @pytest.mark.parametrize("name", ["main.js", "main.ts"])
    @pytest.mark.parametrize("case", OTHER_USES)
    def test_a_call_of_the_own_one_does_not_explain_another_use(
        self, tmp_path, name, case
    ) -> None:
        line, use = self.OTHER_USES[case]
        files = {
            "api.js": "export function save() {}\nexport function x() {}\n",
            name: f"{line}\nfunction save() {{}}\n"
            f"function go() {{\n  save();\n  {use}\n}}\n",
        }
        report = ask(tmp_path, files, "api.save")
        if case == "template string":  # a call of an import, which has an edge
            assert (report.status, report.may_be_incomplete) == ("affected", True)
        else:
            assert_not_reassuring(report)
        assert places(report) == [f"{name}:5"]

    def test_the_same_in_code_outside_functions(self, tmp_path) -> None:
        files = {
            "api.js": "export function save() {}\nexport function x() {}\n",
            "main.js": 'import { save as put } from "./api.js";\n'
            "function save() {}\nsave();\nlater(put);\nrun('api.save()');\n",
        }
        report = ask(tmp_path, files, "api.save")
        assert_not_reassuring(report)
        assert places(report) == ["main.js:4", "main.js:5"]

    @pytest.mark.parametrize("statement", ["import", "export"])
    def test_a_renamed_import_that_leads_nowhere(self, tmp_path, statement) -> None:
        files = {
            "api.js": "export function save() {}\nexport function x() {}\n",
            "app.js": 'import { x } from "./api.js";\n',
            "main.js": f'{statement} {{ save as put }} from "/x/api.js";\n'
            "function save() {}\nsave();\n",
        }
        report = ask(tmp_path, files, "api.save")
        assert_not_reassuring(report)
        assert places(report) == ["main.js:1"]

    @pytest.mark.parametrize(
        "name, second",
        [
            ("main.js", 'import { GET as keep } from "@acme/b";'),
            ("main.js", 'import {\n  GET as keep,\n} from "#lib/b.js";'),
            ("main.js", 'const { GET: keep } = require("#b");'),
            ("main.py", "from weird.b import GET as keep"),
        ],
    )
    def test_one_of_two_renamed_imports_leads_nowhere(
        self, tmp_path, name, second
    ) -> None:
        """That the first is known says nothing about the second."""
        python = name == "main.py"
        first = "from a import GET as put"
        lib = "def GET():\n    pass\n\n\ndef x():\n    pass\n"
        files = {"a.py": lib, "b.py": lib, "app.py": "from b import x\n"}
        if not python:
            first = 'import { GET as put } from "./a.js";'
            lib = "export function GET() {}\nexport function x() {}\n"
            files = {
                "a.js": lib,
                "b.js": lib,
                "app.js": 'import { x } from "./b.js";\n',
            }
        files[name] = f"{first}\n{second}\nput(1)\nkeep(2)\n"
        report = ask(tmp_path, files, "b.GET")
        assert_not_reassuring(report)
        assert places(report) == [f"{name}:{3 if 'GET as keep,' in second else 2}"]

    def test_two_renamed_imports_that_are_both_known(self, tmp_path) -> None:
        lib = "export function GET() {}\nexport function x() {}\n"
        files = {
            "a.js": lib,
            "b.js": lib,
            "main.js": 'import { GET as put } from "./a.js";\n'
            'import { GET as send } from "./a.js";\n'
            'import { x } from "./b.js";\nput(1);\nsend(2);\n',
        }
        assert ask(tmp_path, files, "b.GET").status == "none_found"

    @pytest.mark.parametrize("last", ["b", "weird.c"])
    def test_a_python_function_under_two_names(self, tmp_path, last) -> None:
        lib = "def GET():\n    pass\n\n\ndef x():\n    pass\n"
        text = "from a import GET\nfrom a import GET as fetch\n"
        text += f"from {last} import x as run\n\nGET(1)\nfetch(2)\nrun()\n"
        files = {"a.py": lib, "b.py": lib, "app.py": "from b import x\n"}
        assert ask(tmp_path, {**files, "main.py": text}, "b.GET").status == "none_found"
        text = text.replace("x as run", "GET as run")
        report = ask(tmp_path, {**files, "main.py": text}, "b.GET")
        assert report.status == ("affected" if last == "b" else "unknown")

    def test_a_python_name_that_depends_on_the_system(self, tmp_path) -> None:
        """The map knows only the last one."""
        files = {
            "mac.py": "class Mac:\n    pass\n\n\ndef x():\n    pass\n",
            "unix.py": "class Unix:\n    pass\n",
            "main.py": "import sys\nfrom mac import x\n\nif sys.platform:\n"
            "    from mac import Mac as Result\nelse:\n"
            "    from unix import Unix as Result\n\nResult()\nx()\n",
        }
        report = ask(tmp_path, files, "Mac")
        assert_not_reassuring(report)
        assert places(report) == ["main.py:5"]

    @pytest.mark.parametrize(
        "name, status", [("__all__", "none_found"), ("JOBS", "unknown")]
    )
    def test_names_in_all_are_those_of_the_file(self, tmp_path, name, status) -> None:
        lib = "def save():\n    pass\n\n\ndef x():\n    pass\n"
        files = {
            "api.py": lib,
            "main.py": f'from api import x\n\n{name} = [\n    "x",\n    "save",\n]\n'
            "\n\ndef save():\n    pass\n\n\nsave()\nx()\n",
        }
        assert ask(tmp_path, files, "api.save").status == status

    @pytest.mark.parametrize(
        "code",
        [
            "function go(cb = put(1)) {\n  save();\n}\n",
            "function go(cb = () => put(1)) {\n  save();\n}\n",
            "function go(cb = put(1),\n  b) {\n  save();\n}\n",
            "export function Go({ id = put(), name }) {\n  return save(id);\n}\n",
            "function Go(a = <put />) {\n  save();\n}\n",
            "class A {\n  run(cb = put(1)) {\n    save();\n  }\n}\n",
            "class A {\n  constructor(b = put(1)) {\n    save();\n  }\n}\n",
            "class A extends mix(put(Base)) {\n  x = save();\n}\n",
            "class A extends put.Row {\n  x = save();\n}\n",
            "class A { x = `${put(1)}`;\n  y = save();\n}\n",
            "const Go = ({ a = <put /> }) => {\n  return save(a);\n};\n",
            "const go = (cb = put(() => 1)) => {\n  save();\n};\n",
            "const go = (\n  a,\n  cb = put(1)) => {\n  save();\n};\n",
            "function go(url = `/x/${put(1)}`) {\n  return save(url);\n}\n",
            "function go(a = '() {', cb = put(1)) {\n  save();\n}\n",
            "/* const */ function go(cb = put(1)) {\n  save();\n}\n",
            "function go(cb = { a: put }) {\n  save();\n}\n",
            # other text that the parser does not search for calls
            "import('./x.js').then(() => put(1)); save();\n",
            "function Go() {\n  save();\n  return <p>it's {put(1)}, isn't it</p>;\n}\n",
            "function go() {\n  save();\n  return put\n    (1);\n}\n",
        ],
    )
    def test_a_call_in_a_signature(self, tmp_path, code) -> None:
        """The parser reads no calls before the body, so no edge is about it."""
        files = {
            "api.js": "export function save() {}\nexport function x() {}\n",
            "app.js": 'import { x } from "./api.js";\n',
            "main.jsx": 'import { save as put } from "./api.js";\n'
            f"function save() {{}}\n{code}",
        }
        report = ask(tmp_path, files, "api.save")
        assert_not_reassuring(report)
        line = 3 + code[: code.index("put")].count("\n")
        assert places(report) == [f"main.jsx:{line}"]

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    @pytest.mark.parametrize("last", [".js", ".tsx"])
    @pytest.mark.parametrize(
        "code",
        [
            "const go = function (cb = put(1)) {\n  save();\n};\n",
            "const go = async function* (\n  a,\n  cb = put(1)) {\n  save();\n};\n",
            "window.go = function (cb = put(1)) {\n  save();\n};\n",
            "window.go = (cb = put(1)) => {\n  save();\n};\n",
            "const App = {\n  run(cb = put(1)) {\n    save();\n  },\n};\n",
            "const App = {\n  run: function (cb = put(1)) { save(); },\n};\n",
            "const App = { a() { save(); }, get b() { return put(1); } };\n",
            "function go() {\n  const f = function (cb = put(1)) {};\n  save(f);\n}\n",
            # an address in JSX text is no comment
            "function Go() {\n  save();\n  return <p>http://a.vn {put(1)}</p>;\n}\n",
        ],
    )
    def test_a_call_that_the_parser_reads(self, tmp_path, last, code) -> None:
        """In a function written as a value it reads the parameters as well."""
        files = {
            "api.js": "export function save() {}\nexport function x() {}\n",
            "app.js": 'import { x } from "./api.js";\n',
            "main" + last: 'import { save as put } from "./api.js";\n'
            f"function save() {{}}\n{code}",
        }
        graph = build(write(tmp_path, files))
        assert "api.save" in {edge.target for edge in graph.edges}
        report = QueryEngine(graph).impact_report("api.save")
        assert report.status == "affected"
        assert codes(report) == set() and places(report) == []

    @pytest.mark.parametrize(
        "code",
        [
            # after a signature with types; `put` is no part of one
            "window.go = function (a: Row): Row { save(); return put; };\n",
            "const App = { a() {}, get b(): Row { save(); return put; } };\n",
            "const go = (a: Row) => save(); [put];\n",
            # the graph keeps only the last of two functions with one name
            "function all() {\n  function go(cb = put(1)) {}\n"
            "  function go() {}\n  save(go);\n}\n",
        ],
    )
    def test_a_use_beside_the_types_of_a_declaration(self, tmp_path, code) -> None:
        files = {
            "api.js": "export function save() {}\nexport function x() {}\n",
            "app.js": 'import { x } from "./api.js";\n',
            "main.ts": 'import { save as put } from "./api.js";\n'
            f"function save() {{}}\n{code}",
        }
        report = ask(tmp_path, files, "api.save")
        assert_not_reassuring(report)
        line = 3 + code[: code.index("put")].count("\n")
        assert places(report) == [f"main.ts:{line}"]

    @pytest.mark.parametrize("value", ["GET(1)", "GET", "{ a: GET }"])
    def test_a_default_value_under_its_own_name(self, tmp_path, value) -> None:
        lib = "export function GET() {}\nexport function x() {}\n"
        files = {
            "a.js": lib,
            "b.js": lib,
            "main.ts": 'import { GET as put } from "./a.js";\n'
            'import { GET } from "./b.js";\n'
            f"function go(cb = {value}) {{\n  put();\n}}\n",
        }
        report = ask(tmp_path, files, "b.GET")
        assert_not_reassuring(report)
        assert places(report) == ["main.ts:3"]

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    @pytest.mark.parametrize("last", [".ts", ".jsx"])
    @pytest.mark.parametrize(
        "code",
        [
            # classes and decorators that the parser does not link
            "const make = () => class A extends put { a = save(); };\n",
            "class A { static B = class C extends put {};\n  a = save();\n}\n",
            "class A {\n  @put\n  a = save();\n}\n",
            "class A {\n  @put()\n  a = save();\n}\n",
            # values among the types
            "function go(on, k = on ? 1 : put) {\n  save();\n}\n",
            "function go(k = pick({ a: put })) {\n  save();\n}\n",
            "class A extends mix({ a: put }) {\n  a = save();\n}\n",
            "const go = () => { save(); later(put); };\n",
            "const go = (\n" + "  a,\n" * 59 + "  b = put(1)) => {\n  save();\n};\n",
        ],
    )
    def test_uses_on_the_line_of_a_declaration(self, tmp_path, last, code) -> None:
        files = {
            "api.js": "export function save() {}\nexport function x() {}\n",
            "main" + last: 'import { save as put } from "./api.js";\n'
            f"function save() {{}}\n{code}",
        }
        report = ask(tmp_path, files, "api.save")
        assert_not_reassuring(report)
        assert len(places(report)) == 1

    @pytest.mark.parametrize(
        "code",
        [
            "export const go = (user: User) => {\n  return new User();\n};\n",
            "async function go(id: string): Promise<User> {\n  return new User();\n}\n",
            "const Go: FC<User> = () => {\n  return new User();\n};\n",
            "class A implements User {\n  a = new User();\n}\n",
            "class A {\n  @Input() user: User;\n  a = new User();\n}\n",
            "const go = (\n  id: string,\n): Promise<User> => {\n"
            "  return new User();\n};\n",
            "const go = function (a: User) {\n  return new User();\n};\n",
            "window.go = async (a = 1): Promise<User> => {\n  return new User();\n};\n",
            "const App = {\n  get user(): User {\n    return new User();\n  },\n};\n",
        ],
    )
    def test_a_type_in_a_declaration_counts_as_a_use(self, tmp_path, code) -> None:
        """On purpose: what tells a type from a value hides a use when it is wrong."""
        lib = "export class User {}\nexport function x() {}\n"
        files = {
            "entity.ts": lib,
            "model.ts": lib,
            "app.ts": 'import { x } from "./model";\nx();\n',
            "main.ts": f'import {{ User }} from "./entity";\n{code}',
        }
        line = 2 + code[: code.index("User")].count("\n")
        report = ask(tmp_path, files, "model.User")
        assert_not_reassuring(report)
        assert f"main.ts:{line}" in places(report)
        report = ask(tmp_path, files, "entity.User")
        assert report.status == "affected"
        assert f"main.ts:{line}" in places(report)

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    @pytest.mark.parametrize(
        "code",
        [
            "const Go = ({\n  value,\n}: Props) =>"
            " <List date={day(value)}><Icon />{format}</List>;\n",
            "const Go = ({\n  value,\n}: Props) => <p>a: {format} {day(value)}</p>;\n",
            "const go = (\n  n: number,\n): Fn => {"
            " day(n); if (n<3) return format; };\n",
            "const go = (\n  n: number,\n): Fn => n>3 ? format : day(n);\n",
            "const go = (\n  n: number,\n  f = n>3 ? format : 0) => {\n  day(n);\n};\n",
            "const go = (\n  n: number,\n) => ({ a: format, b: day(n) });\n",
            "const go = (n: number) => (m: number) => n<m ? format : day(m);\n",
            "const go = (n: number) => pick(n as Row, format, day(n));\n",
            "const go = (n: number, cb = n>>1 ? format : 0) => day(n);\n",
            "const f =\n  function (n: number) { day(n); if (n<3) return format; };\n",
            "function go(n: number) { day(n); if (n<3) return format; }\n",
            "function go(n: number, cb = n>0 ? format : 0) {\n  day(n);\n}\n",
            "class A {\n  render() { day(1); return <ul><Row />{format}</ul>; }\n}\n",
            # `format` right before "<" has no edge, nor has one that is compared
            "const go = (n: number) => { day(n); if (n <format) return; };\n",
            "function Go() {\n  day(1);\n  return <format<Row> a={1} />;\n}\n",
        ],
    )
    def test_a_value_beside_types(self, tmp_path, code) -> None:
        lib = "export function format() {}\n"
        files = {
            "dates.ts": lib,
            "money.ts": lib,
            "main.tsx": 'import { format as day } from "./dates";\n'
            f'import {{ format }} from "./money";\n{code}',
        }
        report = ask(tmp_path, files, "money.format")
        assert_not_reassuring(report)
        line = 3 + code[: code.index("format")].count("\n")
        assert places(report) == [f"main.tsx:{line}"]

    @pytest.mark.parametrize(
        "code",
        [
            "class A extends put {\n  a = save();\n}\n",
            "class A {\n  @put\n  run() {\n    save();\n  }\n}\n",
        ],
    )
    def test_an_edge_without_a_call(self, tmp_path, code) -> None:
        files = {
            "api.js": "export function save() {}\nexport function x() {}\n",
            "main.ts": 'import { save as put } from "./api.js";\n'
            f"function save() {{}}\n{code}",
        }
        report = ask(tmp_path, files, "api.save")
        assert report.status == "affected" and places(report) == []

    @pytest.mark.parametrize(
        "code",
        [
            "function go() {\n  Put(1);\n  later(Put);\n}\n</script>\n",
            "Put(1);\n\n</script>\n<Put />\n",
        ],
    )
    def test_a_renamed_import_in_a_page(self, tmp_path, code) -> None:
        """An edge of the page's script says nothing about its other uses."""
        files = {
            "api.js": "export function Save() {}\n",
            "main.html": '<script type="module">\n'
            f'import {{ Save as Put }} from "./api.js";\n{code}',
        }
        config = Config.auto_detect(write(tmp_path, files))
        config.sources.append(SourceConfig(path=".", language="html"))
        graph = GraphBuilder(config, use_cache=False).build()
        report = QueryEngine(graph).impact_report("Save")
        assert report.status == "affected"
        assert places(report) == ["main.html:5" if "go" in code else "main.html:6"]

    @pytest.mark.parametrize(
        "use, is_linked", [("<Card a />", 1), ("<Card<Row> a />", 0)]
    )
    def test_a_component_with_type_arguments(self, tmp_path, use, is_linked) -> None:
        """The parser links `<Card`, but not when a "<" follows the name."""
        lib = "export function Card() {}\nexport function x() {}\n"
        files = {
            "b.tsx": lib,
            "ui.tsx": lib,
            "main.tsx": 'import { Card as Base } from "./b";\n'
            'import { Card } from "./ui";\nfunction Go() {\n'
            f"  return <Base>{use}</Base>;\n}}\n",
        }
        report = ask(tmp_path, files, "ui.Card")
        assert report.status == ("affected" if is_linked else "unknown")
        assert places(report) == ([] if is_linked else ["main.tsx:4"])

    @pytest.mark.parametrize("renamed", [True, False])
    def test_a_part_of_a_component(self, tmp_path, renamed) -> None:
        """`<Card.Row />` has no edge; `<Base>`, a renamed `Card`, has one."""
        lib = "export function Card() {}\nexport function x() {}\n"
        code = 'import { Card } from "./b";\n'
        outer = "Card"
        if renamed:
            code = 'import { Card as Base } from "./ui";\n' + code
            outer = "Base"
        code += "export function Go() {\n"
        code += f"  return <{outer}><Card.Row /></{outer}>;\n}}\n"
        files = {
            "ui.ts": lib,
            "b.ts": lib,
            "app.ts": 'import { x } from "./b";\n'
            'import { x as y } from "./ui";\nx(y());\n',
            "main.tsx": code,
        }
        if renamed:
            assert_not_reassuring(ask(tmp_path, files, "b.Card"))
        else:
            assert ask(tmp_path, files, "ui.Card").status == "none_found"

    def test_many_comments_after_a_renamed_import(self) -> None:
        """The time must not double with every comment."""
        text = "save /* a */,\n} from './api.js';\n" + "/* ---- */\n" * 26
        start = time.perf_counter()
        assert _RENAMED.match(text) is None
        assert time.perf_counter() - start < 1
        assert _RENAMED.match("save /* a */ /*b*/ as put").group(2) == "put"

    def test_a_comment_in_a_renamed_import(self, tmp_path) -> None:
        files = {
            "api.js": "export function save() {}\nexport function x() {}\n",
            "main.js": 'import { save /* old */ as put } from "./api.js";\n'
            "function save() {}\nsave();\nlater(put);\n",
        }
        report = ask(tmp_path, files, "api.save")
        assert_not_reassuring(report)
        assert places(report) == ["main.js:1"]

    @pytest.mark.parametrize(
        "code",
        [
            "function go(a: ComponentProps<typeof put>) { return put(a); }\n",
            "function go(a: put, b = 1) { return put(a); }\n",
            "function go(a) {\n  return put<Array<Row>>(a);\n}\n",
            "const go = (\n  a,\n) => put(a);\n",
            "class A {\n  @put()\n  run() {\n    save();\n  }\n}\n",
            "class A {\n  @put\n  run() {\n    save();\n  }\n}\n",
            "function go(\n  a = put(1),\n) {\n  return a;\n}\n",
            "function go(a) { return put(a); }\n",
            "const go = (a) => { if (a) { put(a); } };\n",
            "class A {\n  run() { put(1); }\n}\n",
            "class A extends put(Base) {\n  run() {}\n}\n",
        ],
    )
    def test_a_call_after_the_signature_has_an_edge(self, tmp_path, code) -> None:
        files = {
            "api.js": "export function save() {}\nexport function x() {}\n",
            "main.ts": 'import { save as put } from "./api.js";\n'
            f"function save() {{}}\n{code}",
        }
        report = ask(tmp_path, files, "api.save")
        assert report.status == "affected"
        assert codes(report) == set()

    @pytest.mark.parametrize(
        "use",
        [
            'send_task("api.save")',
            "run('python -c \"api.save()\"')",
            'render("{{ save(row) }}")',
            'render("{save(row)}")',
            'render(f"{{save(row)}} {row}")',
            'print(f"{later(save)}")',
        ],
    )
    def test_the_same_in_python(self, tmp_path, use) -> None:
        files = {
            "api.py": "def save():\n    pass\n\n\ndef x():\n    pass\n",
            "main.py": "from api import x\n\n\ndef save():\n    pass\n\n\n"
            f"def go(row):\n    save()\n    {use}\n",
        }
        report = ask(tmp_path, files, "api.save")
        assert_not_reassuring(report)
        assert places(report) == ["main.py:10"]

    @pytest.mark.parametrize(
        "name, use",
        [
            ("main.js", "el.innerHTML = `<b>${save(1)}</b>`;"),
            ("main.js", "el.innerHTML = `${rows.map((r) => save(r))}`;"),
            ("main.js", "el.innerHTML = `\n  <b>${save(1)}</b>`;"),
            ("main.py", 'print(f"<b>{save()}</b>")'),
            ("main.py", 'print(rf"""{x} {save()}""")'),
        ],
    )
    def test_a_call_in_a_template_is_a_call(self, tmp_path, name, use) -> None:
        """It has its own edge, to the function of the file."""
        files = {
            "api.js": "export function save() {}\nexport function x() {}\n",
            "main.js": 'import { x } from "./api.js";\nfunction save() {}\n'
            f"function go() {{\n  {use}\n}}\n",
        }
        if name.endswith(".py"):
            files = {
                "api.py": "def save():\n    pass\n\n\ndef x():\n    pass\n",
                "main.py": "from api import x\n\n\ndef save():\n    pass\n\n\n"
                f"def go():\n    {use}\n",
            }
        report = ask(tmp_path, files, "save")
        found = {m.node.id: (m.status, m.mentions["total"]) for m in report.matches}
        assert found == {"api.save": ("none_found", 0), "main.save": ("affected", 0)}

    @pytest.mark.parametrize("use", ["load<Base>", "<Base.Cell />", "a <Base"])
    def test_a_renamed_import_that_is_no_component(self, tmp_path, use) -> None:
        files = {
            "ui.tsx": "export class Row {}\nexport function x() {}\n",
            "main.tsx": 'import { Row as Base } from "./ui";\n'
            "class Row {}\nfunction go() {\n  new Row();\n"
            f"  return {use};\n}}\n",
        }
        report = ask(tmp_path, files, "ui.Row")
        assert_not_reassuring(report)
        assert places(report) == ["main.tsx:5"]

    def test_a_renamed_component_is_explained(self, tmp_path) -> None:
        files = {
            "ui.jsx": "export function Button() {}\nexport function x() {}\n",
            "main.jsx": 'import { Button as Base, x } from "./ui.jsx";\n'
            "export function Button() {\n  return <Base />;\n}\n",
        }
        report = ask(tmp_path, files, "ui.Button")
        assert report.matches[0].affected == ["main.Button"]
        assert not report.matches[0].mentions["total"]


# HC-AI | ticket: FDD-TOOL-CODEMAP
class TestUsesInStringsAndTemplates:
    """`main` calls its own `save`; the other use may be the one of `api`."""

    JS = {"api.js": "export function save() {}\nexport function x() {}\n"}
    PY = {"api.py": "def save():\n    pass\n\n\ndef x():\n    pass\n"}

    def script(self, use: str, first: str = "save();") -> dict[str, str]:
        text = 'import { x } from "./api.js";\nfunction save() {}\n'
        text += f"function go(on, rows) {{\n  {first}\n  {use}\n}}\n"
        return {**self.JS, "main.js": text}

    def python(self, use: str) -> dict[str, str]:
        text = "from api import x\n\n\ndef save():\n    pass\n\n\n"
        return {**self.PY, "main.py": f"{text}def go():\n    save()\n{use}\n"}

    @pytest.mark.parametrize(
        "use",
        [
            'el.innerHTML = `${on ? `<b onclick=save()>` : ""}`;',
            'el.innerHTML = `${on ? `<script>save()</script>` : ""}`;',
            "el.innerHTML = `a${on ? `b${on ? `<b onclick=save()>` : 1}` : 2}`;",
            "el.innerHTML = `${rows.map((r) => `<li>`).concat(later(save))}`;",
            "el.innerHTML = `${on ? `a` : save}`;",
            "el.innerHTML = `${on ? `a` : api.save()}`;",
            """el.setAttribute("onclick", "return api.save");""",
            """run("const f = api.save; f()");""",
            """run("return on || api.save");""",
            """run("() => api.save");""",
            """run("return on ? api.save : null");""",
            """run("return on ? null : api.save");""",
            """run("[api.save]");""",
            """run("return !api.save");""",
            """run("return x ?? api.save");""",
            """run("api.save?.(1)");""",
            """run("return api?.save");""",
            """run("api.save.call(null)");""",
            """run("later(save)");""",
            """run("return save");""",
            """run("load('https://x.com'); return api.save");""",
            """run("if (on) x(); else return save");""",
            r"""run("x();\nreturn api.save;");""",
            """run("f = Math.max(api.save, 1)");""",
            """run("where = api.save");""",
            # what looks like a comment may be text in JSX
            "el.innerHTML = `<!doctype html>${render(<p>// {api.save}</p>)}`;",
            "el.innerHTML = `${on ? <p>http://a.vn/x//y{api.save(1)}</p> : 1}`;",
            # put in the markup of the template around them
            """el.innerHTML = `<b ${on ? 'data-action="save" disabled' : ''}>`;""",
            """el.innerHTML = `<b ${on ? `data-action="save" disabled` : ''}>`;""",
            "el.innerHTML = `<b ${on ? 'onclick=save disabled' : ''}>`;",
            """el.innerHTML = `${button('data-action="save" class="b"')}`;""",
            "el.innerHTML = `${acts('save, close')}`;",
        ],
    )
    def test_script(self, tmp_path, use) -> None:
        report = ask(tmp_path, self.script(use), "api.save")
        assert_not_reassuring(report)
        assert places(report) == ["main.js:5"]

    @pytest.mark.parametrize(
        "use",
        [
            "el.innerHTML = `${on ? `a` : save(1)}`;",
            "el.innerHTML = `${rows.map((r) => `<li>${save(r)}</li>`).join('')}`;",
            "el.innerHTML = `${fmt('a', save(1))} ${fmt({ a: save(1) })}`;",
            "el.innerHTML = `${/[`}]/.test(on) ? save(1) : '`'}`;",
            "el.innerHTML = `${save(1) /* } ` */} {`;",
            "alert('Please save. Then save again');",
            "db.run('SELECT * FROM a JOIN b ON a.save = b.save');",
            """db.run("UPDATE t SET a = save");""",
            """open("https://x.com/?f=api.save&b=1");""",
            """alert("Set timeout = app.save in the config");""",
            """alert("Please return save");""",
            """alert("Press Ctrl+S => save");""",
            """db.run(" and x.id = y.save");""",
            """db.run(" where x.id = y.save");""",
            """db.run("LEFT OUTER JOIN b ON a.id = b.save");""",
            """db.run("(SELECT 1 FROM a WHERE x = a.save)");""",
            """db.run("WITH x (a) AS (SELECT 1) SELECT x.a = y.save");""",
            """db.run("count(x.save)");""",
        ],
    )
    def test_script_lines_about_its_own(self, tmp_path, use) -> None:
        report = ask(tmp_path, self.script(use), "api.save")
        assert (report.status, places(report)) == ("none_found", [])

    @pytest.mark.parametrize(
        "use",
        [
            "el.innerHTML = `${rows.map((r) => `<li>`).concat(later(save))}`;",
            "el.innerHTML = `${on ? `a` : save}`;",
        ],
    )
    def test_code_after_a_template_in_a_template(self, tmp_path, use) -> None:
        """Seen as text of the outer one, it was no use at all."""
        text = f'import {{ save }} from "./api.js";\n{use}\n'
        report = ask(tmp_path, {**self.JS, "main.js": text}, "save")
        assert_not_reassuring(report)
        assert places(report) == ["main.js:2"]

    @pytest.mark.parametrize(
        "call",
        [
            '`<a href="${on ? `https://x.com/${id}` : put(id)}">x</a>`',
            "`${on ? `don't` : put(1)} 'x'`",
        ],
    )
    def test_a_call_after_a_template_in_a_template(self, tmp_path, call) -> None:
        """The parser has an edge for it, so it is a caller and no doubt."""
        text = 'import { save as put } from "./api.js";\nfunction save() {}\n'
        text += f"function go(on, id) {{\n  save();\n  return {call};\n}}\n"
        report = ask(tmp_path, {**self.JS, "main.js": text}, "api.save")
        assert (report.status, places(report)) == ("affected", [])

    @pytest.mark.parametrize("end", ["", "`;\n", "}`;\n`"])
    def test_a_template_without_an_end(self, tmp_path, end) -> None:
        """A backtick CBM misreads must not hide what comes after it."""
        text = 'import { save } from "./api.js";\n'
        text += f"const quote = <p>`${{</p>;\nlater(save);\n{end}"
        report = ask(tmp_path, {**self.JS, "main.jsx": text}, "save")
        assert_not_reassuring(report)
        assert places(report) == ["main.jsx:3"]

    @pytest.mark.parametrize(
        "use",
        [
            '    run("import api; f = api.save")',
            '    show(\n        """<b onclick="save()">"""\n    )',
            '    show(\n        1,\n        """<b onclick="save()">""",\n    )',
            '    show(  # the page\n        """<b onclick="save()">"""\n    )',
            '    show({\n        "a":\n        """<b onclick="save()">"""\n    })',
            '    y = (\n        """<b onclick="save()">""".strip()\n    )',
            "    y = \\\n        '''<b onclick=\"save()\">'''",
            '    show(\n        """a"""\n        """<b onclick="save()">"""\n    )',
            '    return (  # html\n        """<b onclick="save()">"""\n    )',
            '    exec("from api import save")',
        ],
    )
    def test_python(self, tmp_path, use) -> None:
        report = ask(tmp_path, self.python(use), "api.save")
        assert_not_reassuring(report)
        line = 9 + next(n for n, t in enumerate(use.split("\n"), 1) if "save" in t)
        assert places(report) == [f"main.py:{line}"]

    def test_python_docstrings(self, tmp_path) -> None:
        use = (
            "\n\ndef two():\n"
            '    """\n    Like save() of api.save\n    """\n    return 1\n\n\n'
            'X = [1]\n"""What save() uses."""\n\n\n'
            'Y = "a"\n"""What save() uses."""\n\n\n'
            '# ======\n# more (a,\n# ======\n"""What save() does."""\n\n\n'
            'class A:\n    """Has api.save"""\n\n    y: int = 1\n    """save()"""\n\n'
            '    def stub(self):\n        """Calls save() first."""\n        ...\n'
        )
        files = self.python(use)
        files["main.py"] = '"""Do save() now."""\n' + files["main.py"]
        report = ask(tmp_path, files, "api.save")
        assert (report.status, places(report)) == ("none_found", [])

    @pytest.mark.parametrize(
        "text",
        [
            "function go() {\n  const { put } = load(); put(1);\n}",
            "function go() {\n  let put = load(); put(1);\n}",
            "function go(\n  put) { put(1);\n}",
            "load().then(\n({ put }) => { put(1); });",
            "load().then(\n(put) => put(1));",
            "load().then(\nput => `${put(1)}`);",
            "function go() {\n  for (const { put } of rows) { put(1); }\n}",
            "function go() {\n  const { put, // a; b\n    size } = rows;\n put(1);\n}",
            "function go(\n  put, a = f(g(1))) { put(1);\n}",
            "function go(\n  put, a = () => { b(); }) { put(1);\n}",
            "function go({\n  put, " + "field = null, " * 80 + "}) { put(1);\n}",
            "function go(rows,\n  put /* the store */) { put(1);\n}",
            "function go(rows, // a) b; {\n  put // c) d; {\n) { put(1);\n}",
            "if (rows.some(\n  (put) => { return put(1); })) { go(); }",
            "while (rows.some(\n  put => put(1))) { go(); }",
            "function go(\n  put, a = ')', b = ';', c = '{') { put(1);\n}",
            "function go(\n  put, a = f(g(h(1))), b = { c: { d: { e: 1 } } }) {}",
            "function go() {\n  let a, put; put = load(); put(1);\n}",
            "function go({ a: {\n  b: put } }) { put(1);\n}",
            "load().then((\n  [a, put]) => put(1));",
            "class A {\n  go(put) { put(1); }\n}",
            "try { go(); }\n  catch (put) { put(1); }",
            "for (const\n  [put, b] of rows) { put(1); }",
            "export default\n  function (put, b) { put(1); }",
            "export default (\n  { put }, b) => put(1);",
            "class A {\n  with(put) { put(1); }\n}",
        ],
    )
    def test_a_variable_that_hides_a_renamed_import(self, tmp_path, text) -> None:
        files = {
            "api.js": "export function save() {}\n",
            "store.js": "export function put() {}\nexport function x() {}\n",
            "main.js": 'import { save as put } from "./api.js";\n'
            f'import {{ x }} from "./store.js";\n{text}\n',
        }
        report = ask(tmp_path, files, "store.put")
        assert_not_reassuring(report)
        assert "main.js:4" in places(report)

    @pytest.mark.parametrize("comment", ["/* a */ ", "// a // b\n"])
    def test_many_comments_after_a_renamed_import(self, tmp_path, comment) -> None:
        """A pattern that tries every way to divide them would never end."""
        files = {
            "api.js": "export function save() {}\n",
            "store.js": "export function put() {}\n",
            "main.js": 'import { save as put } from "./api.js";\n'
            f"run(1, put, {comment * 22};\n",
        }
        started = time.perf_counter()
        ask(tmp_path, files, "store.put")
        assert time.perf_counter() - started < 5

    def test_types_of_a_variable_that_hides_a_renamed_import(self, tmp_path) -> None:
        head = 'import { save as put } from "./api";\nimport { x } from "./store";\n'
        files = {
            "api.ts": "export function save() {}\n",
            "store.ts": "export function put() {}\nexport function x() {}\n",
        }
        for text, status in {
            "function go(put: Fn, a?: string): void { put(1); }": "unknown",
            "const go = (put?: Fn): Map<A, B> => put(1);": "unknown",
            "function go({ put }: Props): { a: string } { put(1); }": "unknown",
            "class A { constructor(private readonly put: Fn) { put(1); } }": "unknown",
            "class A { @Post() go(@Body() put: Dto) { return put(1); } }": "unknown",
            "class A { constructor(a: B, @d.Dec put) { put(1); } }": "unknown",
            "class A { constructor(@A(b(1)) @B { put }: C) { put(1); } }": "unknown",
            "class A { @Input() a = put; go() { put(1); } }": "none_found",
            "function go(put): put is A { put(1); }": "unknown",
            "function go(put): typeof Role.enum { put(1); }": "unknown",
            "function go(put): { a: 1 }[] | Map<A, { b: 1 }> { put(1); }": "unknown",
            f"function go(put): Result<{'|'.join('A' * 90)}> {{ put(1); }}": "unknown",
            "enum put { a }": "unknown",
            "const a = on ? run(put) : { a: 1 }; if (a) { b(); }": "none_found",
            "const a = on ? run(put) : null\nif (a) { b(); }": "none_found",
            "const a = on ? run(put) : rows.map((r) => r.id);": "none_found",
            "switch (on) { case run(put): { b(); } }": "none_found",
            "const a = on ? run(put) : null; if (a) { b(); }": "none_found",
            "function go(a = put): void { a(1); }": "none_found",
        }.items():
            report = ask(tmp_path, {**files, "main.ts": f"{head}{text}\n"}, "store.put")
            assert report.status == status, text

    def test_a_renamed_import_is_not_another_function(self, tmp_path) -> None:
        files = {
            "api.js": "export function save() {}\n",
            "store.js": "export function put() {}\nexport function x() {}\n",
            "main.js": 'import { save as put } from "./api.js";\n'
            'import { x } from "./store.js";\n'
            "function go(on) {\n  put(1);\n  later(put);\n"
            "  if (on && put) {\n    put(2);\n  }\n"
            "  for (const x of put) {\n    put(x);\n  }\n"
            "  const a = on ? run(put) : null;\n  if (\n    on &&\n    put\n  ) {}\n"
            "  rows[put] = 1;\n  run({ a: put, put }, [put], (a = put) => { a(); });\n"
            "}\nclass B extends mix(put) {}\n"
            "const row = <Row a={1} put={2} />;\n"
            "const b = <b>{on ? run(put) : null}{on && <i a={1} />}</b>;\n"
            "const c = <b>{on ? run(put) : <i>{on}</i>}</b>;\n"
            "export default wrap(put, 1);\n",
        }
        assert ask(tmp_path, files, "store.put").status == "none_found"
        assert ask(tmp_path, files, "save").status == "affected"

    def test_many_templates_take_no_longer_than_their_size(self, tmp_path) -> None:
        """Whether they are closed or not."""
        texts = ["`${a}` " * 20_000, "`${ " * 20_000, "`${a ? `b` : `" * 10_000]
        files = {
            f"{n}.js": f"function save{n}() {{}}\n{text}\nlater(save{n});\n"
            for n, text in enumerate(texts)
        }
        # many that stand before a "/*", or in one string
        first = 'import { save0 as save1, save2 } from "./0.js";\n'
        files["many.js"] = first + 'route(save1, "/api/v1/*");\n' * 4_000
        files["one.js"] = f"{first}run('update {'save1.' * 8_000}');\n"
        files["deep.js"] = f"{first}{'[save1, ' * 4_000}1{']' * 4_000};\n"
        started = time.perf_counter()
        build(write(tmp_path, files))
        assert time.perf_counter() - started < 8


class TestMentioned:
    """No caller, but the name is used somewhere: unknown, with the place."""

    LIB = {"lib.ts": "export function save() {}\nexport function other() {}\n"}
    IMPORT = 'import { save } from "./lib"\n'

    @pytest.mark.parametrize(
        "files, place",
        [
            ({"a.tsx": IMPORT + "const x = <B onClick={save} />\n"}, "a.tsx:2"),
            ({"a.ts": IMPORT + "const routes = { '/save': save }\n"}, "a.ts:2"),
            ({"a.ts": IMPORT + "button.onclick = save\n"}, "a.ts:2"),
            ({"a.ts": IMPORT + "export default { save }\n"}, "a.ts:2"),
            ({"a.ts": 'import * as lib from "./lib"\nrun(lib.save)\n'}, "a.ts:2"),
            ({"a.ts": 'import { save as s } from "./lib"\nrun(s)\n'}, "a.ts:2"),
            ({"a.ts": 'import "./lib"\nel.innerHTML = `<b @x="save()">`\n'}, "a.ts:2"),
            ({"a.ts": 'import "./lib"\ninvoke("save")\n'}, "a.ts:2"),
            ({"index.ts": 'export { save } from "./lib"\n'}, "index.ts:1"),
            ({"page.html": '<p>\n<button onclick="save()">\n'}, "page.html:2"),
            ({"page.html": '<a href="//x.y"><b onclick="save()">'}, "page.html:1"),
            ({"page.html": '<i accept="image/*"><b onclick="save()">/* */'}, None),
            ({"Page.vue": '<template><b @click="save" /></template>'}, "Page.vue:1"),
            ({"a.tsx": IMPORT + "const x = [\n<save>\n</save>]\n"}, "a.tsx:3"),
            (
                {"a.tsx": IMPORT + "f(<p>(/m) <B onClick={save}>x</B></p>)\n"},
                "a.tsx:2",
            ),
        ],
    )
    def test_typescript(self, tmp_path, files, place) -> None:
        report = ask(tmp_path, {**self.LIB, **files}, "save")
        assert_not_reassuring(report)
        assert "mentioned" in codes(report)
        assert places(report) == [place or "page.html:1"]
        assert places(report)[0] in report.to_text()

    @pytest.mark.parametrize(
        "text",
        [
            "from lib import other\nimport lib\n\nrun(lib.save.delay)\n",
            "import lib\n\n\n\nrun(getattr(lib, 'save'))\n",
            "import lib\n\n\n\ndef f(x: lib.save = None): pass\n",
            "import lib\n\n\n\nrun('python -c \"save(1)\" ')\n",
        ],
    )
    def test_python(self, tmp_path, text) -> None:
        files = {"lib.py": "def save():\n    pass\n", "m.py": text}
        report = ask(tmp_path, files, "save")
        assert_not_reassuring(report)
        assert places(report)[0].startswith("m.py:")

    def test_a_default_export_under_another_name(self, tmp_path) -> None:
        files = {
            "page.tsx": "export default function CustomersPage() {}\n",
            "app.tsx": 'import Page from "./page"\nconst r = { element: Page }\n',
        }
        report = ask(tmp_path, files, "CustomersPage")
        assert_not_reassuring(report)
        assert places(report) == ["app.tsx:2"]

    def test_only_a_few_places_are_kept_with_the_total(self, tmp_path) -> None:
        page = "\n".join(['<b onclick="save()">'] * (MAX_PLACES + 3))
        report = ask(tmp_path, {**self.LIB, "page.html": page}, "save")
        assert report.matches[0].mentions["total"] == MAX_PLACES + 3
        assert places(report) == [f"page.html:{n + 1}" for n in range(MAX_PLACES)]
        assert "and 3 more" in report.to_text()

    def test_code_comes_before_words_in_a_string(self, tmp_path) -> None:
        files = {"a.ts": 'invoke("save")\n', "z.ts": self.IMPORT + "run(save)\n"}
        report = ask(tmp_path, {**self.LIB, **files}, "save")
        assert places(report) == ["z.ts:2", "a.ts:1"]


# HC-AI | ticket: FDD-TOOL-CODEMAP
class TestOverriddenMethods:
    """`self.run()` in a base class runs the method of the class built on it."""

    BASE = (
        "class Base:\n    def chat(self):\n        return self.call_api()\n\n"
        "    def call_api(self):\n        raise NotImplementedError\n"
    )
    CHILD = "class OpenAI(Base):\n    def call_api(self):\n        return 1\n"

    @pytest.mark.parametrize(
        "files",
        [
            {"llm.py": f"{BASE}\n\n{CHILD}"},
            {
                "llm.py": f"from core.base import Base\n\n\n{CHILD}",
                "core/base.py": BASE,
            },
            {
                "llm.py": "from mid import Mid\n\n\n" + CHILD.replace("Base", "Mid"),
                "mid.py": "from base import Base\n\n\nclass Mid(Base):\n    pass\n",
                "base.py": BASE,
            },
        ],
    )
    def test_a_call_in_the_base_class(self, tmp_path, files) -> None:
        files = {**files, "app.py": "from llm import OpenAI\n\nOpenAI().chat()\n"}
        report = ask(tmp_path, files, "OpenAI.call_api")
        assert_not_reassuring(report)
        assert "overrides" in codes(report)
        assert [i.split(".")[-1] for i in report.matches[0].through_family] == ["chat"]
        assert ".Base.chat" in report.to_text()

    def test_a_list_of_direct_callers_is_not_all(self, tmp_path) -> None:
        files = {
            "llm.py": f"{self.BASE}\n\n{self.CHILD}\n"
            "    def ping(self):\n        self.call_api()\n",
            "app.py": "import llm\n",
        }
        report = ask(tmp_path, files, "OpenAI.call_api")
        assert report.matches[0].affected == ["llm.OpenAI.ping"]
        assert report.matches[0].through_family == ["llm.Base.chat"]
        assert report.to_dict()["may_be_incomplete"] is True

    def test_classes_that_name_each_other(self, tmp_path) -> None:
        files = {
            "a.py": "from b import B\n\n\nclass A(B):\n    def run(self): ...\n",
            "b.py": "from a import A\n\n\nclass B(A):\n    pass\n",
        }
        assert ask(tmp_path, files, "run").status == "none_found"

    def test_a_base_class_that_only_calls_it(self, tmp_path) -> None:
        base = "class Base:\n    def chat(self):\n        self.call_api()\n"
        files = {"m.py": f"{base}\n\n{self.CHILD}", "app.py": "import m\n"}
        report = ask(tmp_path, files, "call_api")
        assert_not_reassuring(report)
        assert places(report) == ["m.py:3"]

    def test_the_other_way_round(self, tmp_path) -> None:
        run = "    def run(self):\n        pass\n"
        files = {
            "app.py": "import m\n",
            "m.py": f"class Base:\n{run}\n\nclass Child(Base):\n{run}\n"
            "    def go(self):\n        self.run()\n",
        }
        report = ask(tmp_path, files, "Base.run")
        assert_not_reassuring(report)
        assert report.matches[0].through_family == ["m.Child.go"]

    def test_a_protocol_is_a_base_class_that_is_not_named(self, tmp_path) -> None:
        files = {
            "app.py": "import repo\nimport service\n",
            "ports.py": "from typing import Protocol\n\n\nclass Repo(Protocol):\n"
            "    def fetch(self): ...\n",
            "repo.py": "class SqlRepo:\n    def fetch(self):\n        pass\n",
            "service.py": "from ports import Repo\n\n\nclass Service:\n"
            "    def __init__(self, repo: Repo):\n        self.repo = repo\n\n"
            "    def go(self):\n        self.repo.fetch()\n",
        }
        report = ask(tmp_path, files, "SqlRepo.fetch")
        assert_not_reassuring(report)
        assert report.matches[0].through_family == ["service.Service.go"]

    def test_typescript(self, tmp_path) -> None:
        # A function `run` that is called in the same place must not explain
        # the call of the method
        files = {
            "base.ts": 'import { run } from "./run"\nexport class Base {\n'
            "  exec() {\n    run()\n    this.run()\n  }\n  run() {\n  }\n}\n",
            "child.ts": 'import { Base } from "./base"\n'
            "export class Child extends Base {\n  run() {\n    return 1\n  }\n}\n",
            "run.ts": "export function run() {}\n",
            "app.ts": 'import { Child } from "./child"\nnew Child().exec()\n',
        }
        report = ask(tmp_path, files, "Child.run")
        assert_not_reassuring(report)
        assert places(report) == ["base.ts:5"]

    @pytest.mark.parametrize(
        "name, body",
        [
            (
                "m.py",
                "class A:\n    def go(self, name):\n        getattr(self, name)()\n",
            ),
            ("m.ts", "export class A {\n  go(name) {\n    this[name]()\n  }\n"),
        ],
    )
    def test_a_class_that_calls_its_methods_by_name(self, tmp_path, name, body) -> None:
        method = "\n    def on_save(self):\n        pass\n"
        if name == "m.ts":
            method = "  on_save() {\n  }\n}\n"
        files = {name: body + method, f"app{name[1:]}": "import m\n"}
        if name == "m.ts":
            files["app.ts"] = 'import { A } from "./m"\nnew A().go(1)\n'
        report = ask(tmp_path, files, "on_save")
        assert_not_reassuring(report)
        assert codes(report) == {"called_by_name"}


class TestMixins:
    """A mixin runs in a class that is built on it and on other classes."""

    @pytest.mark.parametrize("base", ["ListView", "generic.ListView", "View"])
    def test_with_a_base_class_from_outside(self, tmp_path, base) -> None:
        files = {
            "views.py": "from django.views import generic\n"
            "from django.views.generic import ListView\n"
            "from mixins import OwnerMixin\nfrom base import View\n\n\n"
            f"class OrderList(OwnerMixin, {base}):\n    pass\n",
            "mixins.py": "class OwnerMixin:\n"
            "    def get_queryset(self):\n        return []\n",
            "base.py": "from django.views.generic import ListView\n\n\n"
            "class View(ListView):\n    pass\n",
        }
        report = ask(tmp_path, files, "OwnerMixin.get_queryset")
        assert_not_reassuring(report)
        assert codes(report) == {"outside_base"}
        assert "part of 'OrderList', a class built on ListView" in report.to_text()

    SVC = (
        "class FmtMixin:\n    def fmt(self):\n        return 1\n\n\n"
        "class Base:\n    def fmt(self):\n        return 0\n\n"
        "    def go(self):\n        return self.fmt()\n\n\n"
        "class Other(Base):\n    def dead(self):\n        return 2\n\n\n"
    )

    @pytest.mark.parametrize(
        "text",
        [
            "class Svc(FmtMixin, Base):\n    pass\n",
            "class Mid(FmtMixin):\n    pass\n\n\nclass Svc(Mid, Other):\n    pass\n",
        ],
    )
    def test_that_overrides_what_the_other_base_calls(self, tmp_path, text) -> None:
        files = {"svc.py": self.SVC + text, "main.py": "import svc\n\nsvc.Svc().go()\n"}
        report = ask(tmp_path, files, "FmtMixin.fmt")
        assert_not_reassuring(report)
        assert codes(report) == {"overrides"}
        assert report.matches[0].through_family == ["svc.Base.go"]

    def test_two_classes_built_on_one_base_do_not_share_methods(self, tmp_path) -> None:
        text = (
            "class Base:\n    def go(self):\n        return 0\n\n\n"
            "class A(Base):\n    def fmt(self):\n        return 1\n\n\n"
            "class B(Base):\n    def fmt(self):\n        return 2\n\n"
            "    def show(self):\n        return self.fmt()\n"
        )
        files = {"svc.py": text, "main.py": "from svc import B\n\nB().show()\n"}
        assert ask(tmp_path, files, "A.fmt").status == "none_found"


class TestProtocolOfAsyncio:
    """The event loop calls its methods; ``typing.Protocol`` calls nothing."""

    @pytest.mark.parametrize(
        "line, base, status",
        [
            ("import asyncio", "asyncio.Protocol", "unknown"),
            ("from asyncio import Protocol", "Protocol", "unknown"),
            ("import typing", "typing.Protocol", "none_found"),
            ("import typing as t", "t.Protocol[int]", "none_found"),
            ("from typing import Protocol", "Protocol", "none_found"),
            ("from typing_extensions import Protocol", "Protocol", "none_found"),
        ],
    )
    def test_each_way_to_write_it(self, tmp_path, line, base, status) -> None:
        files = {
            "echo.py": f"{line}\n\n\nclass Echo({base}):\n"
            "    def data_received(self, data):\n        pass\n",
            "main.py": "import echo\n\nprint(echo.Echo)\n",
        }
        report = ask(tmp_path, files, "Echo.data_received")
        assert report.status == status
        assert codes(report) == ({"outside_base"} if status == "unknown" else set())


class TestExportedInAnObject:
    """An export list only names what the file declares; the rest it uses."""

    @pytest.mark.parametrize(
        "text",
        [
            'const h = require("./helper")\nmodule.exports = { list: h.helper }',
            'const h = require("./helper")\nmodule.exports = {\n  all: h.helper\n}',
            'const h = require("./helper")\nexports.list = h.helper',
            'const h = require("./helper")\nexports.helper = h.helper',
            'const { helper } = require("./helper")\nmodule.exports = { a: [helper] }',
            'const { helper } = require("./helper")\nmodule.exports = { a: 1||helper }',
            'const { helper } = require("./helper")\nmodule.exports = { helper }',
            'const { helper } = require("./helper")\nmodule.exports = helper',
            'const { helper } = require("./helper")\nexports.helper = helper',
            'const { helper } = require("./helper")\nexports.list = [helper]',
        ],
    )
    def test_commonjs(self, tmp_path, text) -> None:
        files = {
            "a.js": text + "\n",
            "main.js": 'const a = require("./a")\nstart(a.list)\n',
            "helper.js": "function helper() {}\nmodule.exports = { helper }\n",
        }
        report = ask(tmp_path, files, "helper")
        assert_not_reassuring(report)
        assert codes(report) == {"mentioned"}
        assert places(report)[0].startswith("a.js:")

    @pytest.mark.parametrize(
        "text",
        [
            'import * as h from "./helper"\nexport default { list: h.helper }',
            'import { helper } from "./helper"\nexport default { plugins: [helper] }',
            'import { helper } from "./helper"\nexport default { helper }',
            'import { helper } from "./helper"\nexport default helper',
            'import { helper } from "./helper"\nexport { helper }',
        ],
    )
    def test_modules(self, tmp_path, text) -> None:
        files = {
            "a.ts": text + "\n",
            "main.ts": 'import * as a from "./a"\nstart(a.list)\n',
            "helper.ts": "export function helper() {}\n",
        }
        report = ask(tmp_path, files, "helper")
        assert_not_reassuring(report)
        assert places(report) == ["a.ts:2"]

    @pytest.mark.parametrize("value", ["[dead]", "[[1], dead, 2]", "1 || dead"])
    def test_a_function_of_the_file_itself(self, tmp_path, value) -> None:
        files = {
            "app.js": 'const { all } = require("./lib")\nstart(all)\n',
            "lib.js": f"function dead() {{}}\nmodule.exports = {{ all: {value} }}\n",
        }
        report = ask(tmp_path, files, "dead")
        assert_not_reassuring(report)
        assert codes(report) == {"mentioned"}

    def test_a_function_of_the_file_under_another_name(self, tmp_path) -> None:
        files = {
            "app.js": 'const lib = require("./lib")\nstart(lib.all)\n',
            "lib.js": "function dead() {}\nmodule.exports = { all: dead }\n",
        }
        report = ask(tmp_path, files, "dead")
        assert_not_reassuring(report)
        assert codes(report) == {"mentioned"}


class TestObjectsOfTheProjectInAPackage:
    """Only what stands right after a package belongs to the package."""

    CART = "class Cart:\n    def add_item(self, x):\n        pass\n"

    @pytest.mark.parametrize(
        "text",
        [
            "import streamlit as st\n\nst.session_state.cart.add_item(1)\n",
            "from flask import g\n\ng.cart.add_item(1)\n",
            "from flask import current_app\n\ncurrent_app.x.add_item(1)\n",
            # a name taken out of a package can be an object of the project
            "from flask_login import current_user\n\ncurrent_user.add_item(1)\n",
        ],
    )
    def test_a_call_on_it_counts(self, tmp_path, text) -> None:
        files = {"cart.py": self.CART, "app.py": f"import cart\n{text}"}
        report = ask(tmp_path, files, "add_item")
        assert_not_reassuring(report)
        assert places(report) == ["app.py:4"]

    def test_an_assignment_runs_the_setter(self, tmp_path) -> None:
        files = {
            "app.py": "from m import User\n\nUser().full = 1\n",
            "m.py": "class User:\n    @property\n    def full(self):\n"
            "        return 1\n\n    @full.setter\n    def full(self, value):\n"
            "        pass\n",
        }
        report = ask(tmp_path, files, "full")
        assert_not_reassuring(report)
        assert places(report) == ["app.py:3"]


class TestImportedUnderAnotherName:
    CJS = {"mw/auth.js": "const verify = (req) => {\n}\n\nmodule.exports = verify;\n"}
    ESM = {
        "src/api.ts": "export default function fetchUsers() {}\nexport const u = 1\n",
        "src/main.ts": 'import { u } from "./api"\nconsole.log(u)\n',
    }

    def test_module_exports_passed_on(self, tmp_path) -> None:
        use = "const auth = require('../mw/auth');\n\nrouter.get('/me', auth)\n"
        report = ask(tmp_path, {**self.CJS, "routes/me.js": use}, "verify")
        assert_not_reassuring(report)
        assert places(report) == ["routes/me.js:3"]

    def test_module_exports_called(self, tmp_path) -> None:
        use = "const auth = require('./mw/auth');\nfunction go() {\n  auth()\n}\n"
        report = ask(tmp_path, {**self.CJS, "app.js": use}, "verify")
        assert report.matches[0].affected == ["app.go"]

    @pytest.mark.parametrize("name", ["App.vue", "App.svelte"])
    def test_in_a_component_that_is_not_parsed(self, tmp_path, name) -> None:
        page = "<script setup>\nimport api from './api'\napi()\n</script>\n"
        report = ask(tmp_path, {**self.ESM, f"src/{name}": page}, "fetchUsers")
        assert_not_reassuring(report)
        assert places(report) == [f"src/{name}:2", f"src/{name}:3"]

    @pytest.mark.parametrize(
        "name, text",
        [
            ("a.ts", 'import users from "@lib/api"\nrun(users)\n'),
            ("A.svelte", '<script>\nimport users from "$lib/api"\n</script>\n'),
        ],
    )
    def test_through_an_alias_that_cannot_be_followed(
        self, tmp_path, name, text
    ) -> None:
        report = ask(tmp_path, {**self.ESM, f"src/{name}": text}, "fetchUsers")
        assert_not_reassuring(report)
        assert codes(report) == {"import_not_resolved"}
        assert f"src/{name}" in report.to_text()

    @pytest.mark.parametrize(
        "use",
        [
            "el.innerHTML = `${later(put)}`;",
            "el.innerHTML = `<b>${put}</b>`;",
            """el.innerHTML = '<b onclick="put()">';""",
        ],
    )
    def test_in_a_string(self, tmp_path, use) -> None:
        files = {
            "api.js": "export function save() {}\nexport function x() {}\n",
            "main.js": f'import {{ save as put }} from "./api.js";\n{use}\n',
        }
        report = ask(tmp_path, files, "save")
        assert_not_reassuring(report)
        assert places(report) == ["main.js:2"]

    @pytest.mark.parametrize(
        "use, lines",
        [
            ("""el.innerHTML = '<b onclick="store.put()">';""", [4]),
            ("store.put(2);", [4]),
            ("later(store.put);", [4]),
            # `put` has another meaning somewhere, so the call in line 3 is in doubt
            ("load().then(({ put }) => { el.innerHTML = `${put(2)}`; });", [3, 4]),
        ],
    )
    def test_a_function_that_has_the_other_name(self, tmp_path, use, lines) -> None:
        files = {
            "api.js": "export function save() {}\n",
            "store.js": "export function put() {}\nexport function x() {}\n",
            "main.js": 'import { save as put } from "./api.js";\n'
            f'import * as store from "./store.js";\nput(1);\n{use}\n',
        }
        report = ask(tmp_path, files, "put")
        if use == "store.put(2);":  # a call of an import, which has an edge
            assert (report.status, report.may_be_incomplete) == ("affected", False)
            return
        assert_not_reassuring(report)
        assert places(report) == [f"main.js:{line}" for line in lines]

    def test_a_list_that_has_the_other_name(self, tmp_path) -> None:
        files = {
            "api.js": "export const save = () => [];\n",
            "store.js": "export function put() {}\nexport function x() {}\n",
            "main.js": 'import { save as put } from "./api.js";\n'
            'import { x } from "./store.js";\nrun(...put);\n',
        }
        assert ask(tmp_path, files, "put").status == "none_found"
        assert ask(tmp_path, files, "save").status == "unknown"

    @pytest.mark.parametrize("own", ["", "function save() {}\nsave();\n"])
    @pytest.mark.parametrize(
        "line",
        [
            "export default put;",
            "export default debounce(put, 1);",
            "export { put as run };",
            "module.exports = { onSave: put };",
        ],
    )
    def test_exported_again(self, tmp_path, own, line) -> None:
        files = {
            "api.js": "export function save() {}\nexport function x() {}\n",
            "main.js": f'import {{ save as put }} from "./api.js";\n{own}{line}\n',
            "app.js": 'import run from "./main.js";\nlater(run);\n',
        }
        report = ask(tmp_path, files, "api.save")
        assert_not_reassuring(report)
        assert f"main.js:{2 + own.count(chr(10))}" in places(report)

    def test_a_template_with_many_calls(self, tmp_path) -> None:
        """Each call looks for its own "{", which must not take ever longer."""
        lib = "export function save() {}\nexport function x() {}\n"
        text = "function save() {}\nel.innerHTML = `${x} { " + "save() " * 20_000
        write(tmp_path, {"api.js": lib, "main.js": f"{text}`;\n"})
        started = time.perf_counter()
        build(tmp_path)
        assert time.perf_counter() - started < 4


class TestNamesInAList:
    TOOLS = "def get_weather():\n    pass\n\n\ndef get_time():\n    pass\n"

    @pytest.mark.parametrize("name", ["get_weather", "get_time"])
    def test_every_element_counts(self, tmp_path, name) -> None:
        text = "import tools\n\nALLOWED = ['get_weather', 'get_time']\n"
        report = ask(tmp_path, {"tools.py": self.TOOLS, "main.py": text}, name)
        assert_not_reassuring(report)
        assert places(report) == ["main.py:3"]

    def test_a_dotted_name(self, tmp_path) -> None:
        files = {
            "mw.py": "class Audit:\n    pass\n\n\ndef x():\n    pass\n",
            "app.py": "from mw import x\n\nx()\n",
            "settings.py": "MIDDLEWARE = ['mw.Audit']\n",
        }
        report = ask(tmp_path, files, "Audit")
        assert_not_reassuring(report)
        assert places(report) == ["settings.py:1"]


class TestFilesThatAreNotClosed:
    """An import of one function says nothing about who uses the others."""

    ROUTE = "export async function GET() {}\nexport async function DELETE() {}\n"
    TASKS = "def ping():\n    pass\n"
    HANDLERS = "export const ping = () => {}\n"

    @pytest.mark.parametrize(
        "files, name, code",
        [
            (
                {
                    "app/x/route.ts": ROUTE,
                    "app/x/route.test.ts": 'import { GET } from "./route"\nGET()\n',
                },
                "DELETE",
                "file_not_imported",
            ),
            (
                {
                    "app/x/route.ts": ROUTE,
                    "app/page.ts": 'import { GET } from "./x/route"\nGET()\n',
                },
                "DELETE",
                "entry_point",
            ),
            (
                {
                    "fn.py": "def lambda_handler(event, ctx):\n    pass\n\n\n"
                    "def parse(e):\n    pass\n",
                    "local.py": "from fn import parse\n\nparse(1)\n",
                },
                "lambda_handler",
                "entry_point",
            ),
            (
                {
                    "home.tsx": "export default function Home() {}\n"
                    "export async function generateMetadata() {}\n",
                    "app.tsx": 'import Home from "./home"\nrender(<Home />)\n',
                },
                "generateMetadata",
                "entry_point",
            ),
        ],
    )
    def test_called_by_a_framework(self, tmp_path, files, name, code) -> None:
        report = ask(tmp_path, files, name)
        assert_not_reassuring(report)
        assert codes(report) == {code}

    @pytest.mark.parametrize(
        "files",
        [
            {
                "tasks.py": TASKS,
                "a.py": "import inspect\nimport tasks\n\n"
                "for _, f in inspect.getmembers(tasks):\n    f()\n",
            },
            {
                "jobs/tasks.py": TASKS,
                "a.py": "from jobs import tasks as t\n\n\ndef go():\n    run(t)\n",
            },
            {
                "tasks.py": TASKS,
                "a.py": "import tasks\n\n\ndef go(n):\n    getattr(tasks, 'p' + n)()\n",
            },
            {
                "h.ts": HANDLERS,
                "a.ts": 'import * as h from "./h"\nObject.values(h).map(f => f())\n',
            },
            {
                "h.ts": HANDLERS,
                "a.ts": 'import * as h from "./h"\nexport function go(n) {\n'
                "  return h[n]()\n}\n",
            },
            {
                "lib.ts": HANDLERS,
                "index.ts": 'export * from "./lib"\n',
                "a.ts": 'import * as h from "./index"\nregister({ ...h })\n',
            },
            {
                "h.js": "function ping() {}\nmodule.exports = { ping }\n",
                "a.js": "const root = require('./h')\nserve({ rootValue: root })\n",
            },
            {
                "h.ts": HANDLERS,
                "a.ts": 'import { ping } from "./h"\n',
                "A.vue": "<script>\nimport * as h from './h'\nuse({...h})\n</script>",
            },
        ],
    )
    def test_a_module_used_as_a_value(self, tmp_path, files) -> None:
        report = ask(tmp_path, files, "ping")
        assert_not_reassuring(report)
        assert codes(report) == {"file_used_as_value"}

    @pytest.mark.parametrize(
        "text",
        [
            "const all = import.meta.glob('./mods/*.ts')\n",
            "const all = require.context('./mods', true)\n",
            "export const load = (n) => import(`./mods/${n}`)\n",
        ],
    )
    def test_a_folder_loaded_by_pattern(self, tmp_path, text) -> None:
        files = {
            "mods/a.ts": "export function setup() {}\nexport const k = 1\n",
            "b.ts": 'import { k } from "./mods/a"\n',
            "main.ts": text,
        }
        report = ask(tmp_path, files, "setup")
        assert_not_reassuring(report)
        assert codes(report) == {"file_loaded_whole"}

    @pytest.mark.parametrize("name", ["__getattr__", "_repr_html_"])
    def test_names_python_and_tools_look_for(self, tmp_path, name) -> None:
        files = {
            "app.py": "from m import x\n\nx()\n",
            "m.py": f"def x():\n    pass\n\n\ndef {name}(self):\n    pass\n",
        }
        report = ask(tmp_path, files, name)
        assert_not_reassuring(report)
        assert codes(report) == {"special_name"}


class TestCalledByTheLanguageOrATool:
    @pytest.mark.parametrize(
        "name", ["constructor", "toJSON", "toString", "valueOf", "next", "then"]
    )
    def test_methods_javascript_calls(self, tmp_path, name) -> None:
        files = {
            "app.ts": 'import { used } from "./box"\nused()\n',
            "box.ts": f"export function used() {{}}\nclass Box {{\n  {name}() {{\n"
            "    return 1\n  }\n  dead() {\n    return 2\n  }\n}\n",
        }
        report = ask(tmp_path, files, f"Box.{name}")
        assert_not_reassuring(report)
        assert codes(report) == {"special_name"}
        assert ask(tmp_path, files, "Box.dead").status == "none_found"

    @pytest.mark.parametrize("name", ["return", "[Symbol.iterator]"])
    def test_methods_that_are_not_in_the_map(self, tmp_path, name) -> None:
        text = f"export class Box {{\n  {name}() {{\n    return 1\n  }}\n}}\n"
        assert_not_reassuring(ask(tmp_path, {"box.ts": text}, name))

    def test_a_python_method_of_that_name(self, tmp_path) -> None:
        files = {
            "main.py": "from box import Box\n\nprint(Box)\n",
            "box.py": "class Box:\n    def then(self):\n        return 1\n",
        }
        assert ask(tmp_path, files, "Box.then").status == "none_found"

    def test_a_function_in_a_test_helper(self, tmp_path) -> None:
        files = {
            "tests/test_a.py": "from tests.helpers import used\n\nused()\n",
            "tests/helpers.py": "def used():\n    pass\n\n\ndef dead():\n    pass\n",
        }
        report = ask(tmp_path, files, "dead")
        assert_not_reassuring(report)
        assert codes(report) == {"entry_point"}

    def test_a_file_loaded_through_an_alias_that_cannot_be_followed(
        self, tmp_path
    ) -> None:
        files = {
            "app.ts": 'import { used } from "./lib/jobs"\nused()\n'
            'const jobs = await import("@lib/jobs")\n',
            "lib/jobs.ts": "export function used() {}\nexport function dead() {}\n",
        }
        report = ask(tmp_path, files, "dead")
        assert_not_reassuring(report)
        assert codes(report) == {"file_loaded_whole"}


class TestGlobalScripts:
    @pytest.mark.parametrize(
        "text", ["function sendDaily() {\n}\n", "const sendDaily = () => {\n}\n"]
    )
    def test_a_function_of_a_plain_script(self, tmp_path, text) -> None:
        report = ask(tmp_path, {"Code.js": text}, "sendDaily")
        assert_not_reassuring(report)
        assert codes(report) == {"file_not_imported"}

    @pytest.mark.parametrize(
        "suffix", ["pug", "handlebars", "hbs", "njk", "phtml", "gs"]
    )
    def test_templates_are_searched(self, tmp_path, suffix) -> None:
        page = f"i.{suffix}"
        files = {
            **TestMentioned.LIB,
            "a.ts": 'import { other } from "./lib"\nother()\n',
        }
        report = ask(tmp_path, {**files, page: "button(onclick='save()')\n"}, "save")
        assert_not_reassuring(report)
        assert places(report) == [f"{page}:1"]

    def test_text_that_looks_like_a_comment(self, tmp_path) -> None:
        page = '<span>// 01</span><button onclick="save()">x</button>\n'
        report = ask(tmp_path, {**TestMentioned.LIB, "i.html": page}, "save")
        assert places(report) == ["i.html:1"]

    def test_a_quote_in_a_regular_expression(self, tmp_path) -> None:
        text = (
            'import { save } from "./lib"\n'
            'const f = r => r.replace(/"/g, \'\').split(",").map(save || r).join("")\n'
        )
        report = ask(tmp_path, {**TestMentioned.LIB, "a.ts": text}, "save")
        assert_not_reassuring(report)
        assert places(report) == ["a.ts:2"]


# HC-AI | ticket: FDD-TOOL-CODEMAP
class TestFunctionsWrittenAsValues:
    """`const f = function`, `window.f = ...` and methods in an object (CBM-JSFN).

    Every case is asked twice: in a script that another file imports, and in a
    `<script type="module">` of a page.
    """

    LIB = "export function used() {}\nexport function other() {}\n"
    HEAD = 'import { used } from "./lib.js";\nused();\n'  # two lines

    def _ask(self, root: Path, kind: str, code: str, name: str) -> ImpactReport:
        code = f"{self.HEAD}{code}\n"
        if kind == "script":
            files = {
                "app.js": f"{code}export function run() {{}}\n",
                "main.js": 'import { run } from "./app.js";\nrun();\n',
            }
        else:
            files = {"app.html": f'<script type="module">\n{code}</script>\n'}
        write(root, {"lib.js": self.LIB, **files})
        config = Config(
            project="values",
            sources=[
                SourceConfig(path=".", language=language)
                for language in ("typescript", "html")
            ],
            project_root=root,
        )
        report = QueryEngine(GraphBuilder(config, use_cache=False).build())
        return report.impact_report(name)

    UNUSED = {
        "function expression": "const f = async function () {};",
        "typed": "const f: Handler = function () {};",
        "assigned again": "let f = function () {};\nf = null;",
        "calls itself": "const f = function () { f(); };",
        "method": "const App = { f() {}, go() {} };\nApp.go();",
        "property": "const App = {\n  f: function () {},\n  go: () => 1,\n};\nApp.go()",
        "method that calls itself": "const App = {\n  f() {\n    App.f();\n  },\n};",
        "getter and setter": "const App = {\n  get f() {},\n  set f(v) {},\n};",
        "named in a comment": "const App = {\n  f() {},\n}; // App.f() and App",
        "bound method": (
            "const App = {\n  f() {},\n  go() { later(this.go.bind(this)); },\n"
            "};\nApp.go();"
        ),
    }

    @pytest.mark.parametrize("kind", ["script", "page"])
    @pytest.mark.parametrize("case", UNUSED)
    def test_the_declaration_is_not_a_use(self, tmp_path, kind, case) -> None:
        report = self._ask(tmp_path, kind, self.UNUSED[case], "f")
        assert (report.status, codes(report)) == ("none_found", set())

    # code after the import, and the places that are listed (lines count from it)
    USED = {
        "passed on": ("const f = function () {};\nlater(f);", [2]),
        "passed on, same line": ("const f = function () {}; later(f);", [1]),
        "method passed on": ("const App = {\n  f() {},\n};\nlater(App.f);", [4]),
        "method, same line": ("const App = { f() {}, go: () => later(App.f) };", [1]),
        "in a string": (
            "const App = {\n  f() {},\n};\nadd('<b onclick=\"App.f()\">');",
            [4],
        ),
        "setter": ("const App = {\n  set f(v) {},\n};\nApp.f = 1;", [4]),
        "getter": ("const App = {\n  get f() {},\n};\nlog(App.f);", [4]),
    }

    @pytest.mark.parametrize("kind", ["script", "page"])
    @pytest.mark.parametrize("case", USED)
    @pytest.mark.parametrize("name", ["f", "save_all"])
    def test_a_use_without_a_call(self, tmp_path, kind, case, name) -> None:
        code, lines = self.USED[case]
        code = re.sub(r"\bf\b", name, code)
        report = self._ask(tmp_path, kind, code, name)
        assert_not_reassuring(report)
        assert codes(report) == {"mentioned"}
        first = 2 if kind == "script" else 3
        file = "app.js" if kind == "script" else "app.html"
        assert places(report) == [f"{file}:{first + line}" for line in lines]

    WHOLE = {
        "passed on": "const App = {\n  f() {},\n};\nregister(App);",
        "exported": "export const App = {\n  f() {},\n};",
        "in an export list": "const App = {\n  f() {},\n};\nexport { App as Main };",
        "default export": "const App = {\n  f() {},\n};\nexport default App;",
        "spread": "const App = {\n  f() {},\n};\nconst all = { ...App };",
        "by a computed name": "const App = {\n  f() {},\n};\nApp[name]();",
        "in a template": "const App = {\n  f() {},\n};\nlog(`${App}`);",
        "through this": (
            "const App = {\n  f() {},\n  go(name) { this[name](); },\n};\nApp.go();"
        ),
        "through this in a wrapped function": (
            "const App = {\n  f() {},\n  go: debounce(function (k) { this[k](); }),\n"
            "  start() { App.go(x); },\n};\nApp.start();"
        ),
        "through this in a quoted name": (
            "const App = {\n  f() {},\n  'key-press'(k) { this[k](); },\n};"
        ),
        "through this in a computed name": (
            "const App = {\n  f() {},\n  [event](k) { this[k](); },\n};"
        ),
        "bound to a function from elsewhere": (
            "const App = {\n  f() {},\n  go() { init.bind(this)(); },\n};\nApp.go();"
        ),
        "copied to window": "const App = {\n  f() {},\n};\nwindow.App = App;",
        "made on window": "window.App = {\n  f() {},\n};",
    }

    @pytest.mark.parametrize("kind", ["script", "page"])
    @pytest.mark.parametrize("case", WHOLE)
    def test_the_object_is_used_as_a_whole(self, tmp_path, kind, case) -> None:
        report = self._ask(tmp_path, kind, self.WHOLE[case], "f")
        assert_not_reassuring(report)
        assert codes(report) == {"object_shared"}

    @pytest.mark.parametrize("kind", ["script", "page"])
    @pytest.mark.parametrize(
        "line",
        [
            "window.onload = function () { used(); };",
            "window.onload = () => used();",
            "(window as any).onload = async () => used();",
        ],
    )
    def test_the_browser_may_call_it(self, tmp_path, kind, line) -> None:
        report = self._ask(tmp_path, kind, line, "onload")
        assert_not_reassuring(report)
        assert codes(report) == {"on_window"}
        [used] = self._ask(tmp_path, kind, line, "used").matches
        assert [end["from_outside"] for end in used.open_ends] == [True]

    # `f` is used by the function written after it
    NEIGHBOURS = {
        "regular expression": r"(s) => /\(/.test(s)",
        "JSX text": "(r) => (<b>{r.name} :(</b>)",
        "missing brace": "function () { if (x) { go(); }",
    }

    @pytest.mark.parametrize("kind", ["script", "page"])
    @pytest.mark.parametrize("case", NEIGHBOURS)
    def test_a_use_in_the_next_method(self, tmp_path, kind, case) -> None:
        code = f"const App = {{\n  f: {self.NEIGHBOURS[case]},\n  go: () => run(App.f),"
        report = self._ask(tmp_path, kind, f"{code}\n}};\nApp.go();", "f")
        assert_not_reassuring(report)

    @pytest.mark.parametrize("kind", ["script", "page"])
    def test_a_wrapper_on_window_uses_the_function(self, tmp_path, kind) -> None:
        code = "function save(a) {\n  used();\n}\nwindow.save = () => save(1);"
        report = self._ask(tmp_path, kind, code, "save")
        [save] = report.matches
        assert (save.status, save.node.line_start) == (
            "affected",
            3 if kind == "script" else 4,
        )

    # code that has the look of a module, in a script that shares all it declares
    NO_MODULE = [
        "require(['x'], function () { App.boot(); });",
        "customElements.define('x-app', class extends HTMLElement {});",
        "if (typeof exports === 'object') { boot(exports); }",
        "if (typeof module !== 'undefined') module.exports = { boot };",
        "import('./x.js').then(boot);",
        "const menu = {\n  import: 1,\n  export: 2,\n};",
        "const menu = {\n  import() {},\n  export() {},\n};",
        "const menu = { exports: [boot] };",
    ]
    APP = "const App = {\n  boot() {},\n  undo() {},\n};\nfunction undone() {}\n"

    @pytest.mark.parametrize("name", ["undo", "undone"])
    @pytest.mark.parametrize("line", NO_MODULE)
    def test_a_plain_script_shares_what_it_declares(self, tmp_path, line, name) -> None:
        report = ask(tmp_path, {"app.js": f"{self.APP}{line}\n"}, name)
        assert_not_reassuring(report)

    @pytest.mark.parametrize("line", [*NO_MODULE, "require('x');", "define(boot);"])
    def test_a_script_of_a_page_shares_its_objects(self, tmp_path, line) -> None:
        page = f"<script>\n{self.APP}{line}\n</script>\n<script>App[k]()</script>\n"
        report = ask(tmp_path, {"index.html": page}, "undo")
        assert_not_reassuring(report)
        assert "object_shared" in codes(report)

    # the parser takes the code around `App` or `this` for a string or a comment
    HIDDEN = {
        "apostrophes": "const v = <p>We've <Form app={App} /> and that's</p>;",
        "spread": "const v = <p>We've <Form {...App} /> and that's</p>;",
        "looked up": "const v = <p>We've {App[k]()} and that's</p>;",
        "slashes": "const v = <i>Page {n} / {used(App)}</i>;",
        "quotes": """const v = <p>"{used(App)}"</p>;""",
        "templates": 'const v = `${q.map((x) => `<li id="${used(App)}">`)}`;',
        "regular expression": """if (q) /["']/.test(q) && used(App, "x");""",
        "line comment": "const v = <p>a // {used(App)}</p>;",
        "block comment": "const v = <p>a /* {used(App)}</p>;",
        "string on two lines": "const v = 'a \\\nb'; used(App); const w = 'c';",
        "returned": """function v() { if (q) /["']/.test(q); return App; } // it's""",
    }

    @pytest.mark.parametrize("kind", ["script", "page"])
    @pytest.mark.parametrize("case", HIDDEN)
    def test_the_object_is_used_in_code_that_looks_like_text(
        self, tmp_path, kind, case
    ) -> None:
        code = f"const App = {{\n  f() {{}},\n}};\n{self.HIDDEN[case]}"
        report = self._ask(tmp_path, kind, code, "f")
        assert_not_reassuring(report)
        assert "object_shared" in codes(report)

    @pytest.mark.parametrize("kind", ["script", "page"])
    @pytest.mark.parametrize("use", ["used(this)", "this[x]()"])
    def test_this_is_used_in_code_that_looks_like_text(
        self, tmp_path, kind, use
    ) -> None:
        inner = f'`<li id="${{{use}}}">`'
        code = (
            "const App = {\n  f() {},\n"
            f"  go() {{ return `${{q.map((x) => {inner})}}`; }},\n}};\nApp.go();"
        )
        assert_not_reassuring(self._ask(tmp_path, kind, code, "f"))

    @pytest.mark.parametrize("kind", ["script", "page"])
    @pytest.mark.parametrize(
        "text",
        [
            "// App is what the page uses, see App.\n/* the App, and this */",
            "q('App'); q(\"the App\");",
            "function v() { return q(function () { return this; }); }",
            "",
        ],
    )
    def test_words_about_the_object_are_no_use(self, tmp_path, kind, text) -> None:
        code = f"const App = {{\n  f() {{}}, // this one\n}}; q(this);\n{text}"
        assert self._ask(tmp_path, kind, code, "f").matches[0].status == "none_found"

    @pytest.mark.parametrize("kind", ["script", "page"])
    @pytest.mark.parametrize(
        "other", ["...Emitter.prototype", "__proto__: Base", "g() {}, ...mixin(q)"]
    )
    def test_an_object_built_on_another_one(self, tmp_path, kind, other) -> None:
        """The other one may call `this.f()`, in a package CBM does not read."""
        for members in (f"{other}, f() {{}}", f"f() {{}}, {other}"):
            code = f"const App = {{ {members} }};\nApp.emit('x');"
            assert_not_reassuring(self._ask(tmp_path, kind, code, "f"))

    @pytest.mark.parametrize("kind", ["script", "page"])
    def test_a_spread_inside_a_method_is_no_base(self, tmp_path, kind) -> None:
        code = (
            "const App = {\n  f(...a) { q(...a); return { ...q }; },\n"
            "  get v() { return 1; },\n  set v(x) {},\n};"
        )
        assert self._ask(tmp_path, kind, code, "f").matches[0].status == "none_found"
        assert "shares_name" not in codes(self._ask(tmp_path, kind, code, "v"))

    @pytest.mark.parametrize("kind", ["script", "page"])
    @pytest.mark.parametrize(
        "tail", ["[used.mode]();", "[k]?.();", " || other;\nh.call(q);", "\n[k]();"]
    )
    def test_the_variable_is_not_the_object(self, tmp_path, kind, tail) -> None:
        """One of the two runs, and nothing says which."""
        code = f"const day = {{ f() {{}}, g() {{}} }}{tail}"
        assert_not_reassuring(self._ask(tmp_path, kind, code, "f"))

    @pytest.mark.parametrize("kind", ["script", "page"])
    @pytest.mark.parametrize(
        "tail", [".bind(q)();", " || q;\nq(1);", "\n[1].forEach(q);", "`x`;", ".name;"]
    )
    def test_the_variable_is_not_the_function(self, tmp_path, kind, tail) -> None:
        code = f"const f = function () {{ used(); }}{tail}"
        assert_not_reassuring(self._ask(tmp_path, kind, code, "f"))

    # the first function is the one `main` finds, or the outermost
    SAME_NAME = {
        "in a callback": (
            "export function f(x) {\n  used(x);\n}\n"
            "other(() => {\n  const f = function () {};\n});"
        ),
        "both values": (
            "export const f = function (x) {\n  used(x);\n};\n"
            "other(() => {\n  const f = function () {};\n});"
        ),
        "on window": (
            "other(() => {\n  function f() {}\n});\nwindow.f = function () {};"
        ),
        "equally deep": (
            "if (q) {\n  var f = function () { used(); };\n} else {\n"
            "  var f = function () {};\n}"
        ),
    }

    @pytest.mark.parametrize("kind", ["script", "page"])
    @pytest.mark.parametrize("case", SAME_NAME)
    def test_another_function_of_the_same_name(self, tmp_path, kind, case) -> None:
        report = self._ask(tmp_path, kind, self.SAME_NAME[case], "f")
        assert_not_reassuring(report)
        assert "shares_name" in codes(report)
        [match] = report.matches
        line = {"on window": 4, "equally deep": 6}.get(case, 3) + (kind == "page")
        assert match.node.line_start == line

    @pytest.mark.parametrize("kind", ["script", "page"])
    def test_this_of_an_arrow_function_may_be_anything(self, tmp_path, kind) -> None:
        code = (
            "class Svc {\n  save() {}\n  api() {\n"
            "    const api = { save: () => this.save() };\n    return api;\n  }\n}"
        )
        [method] = self._ask(tmp_path, kind, code, "Svc.save").matches
        assert (method.status, codes_of(method)) == ("unknown", {"mentioned"})

    @pytest.mark.parametrize("kind", ["script", "page"])
    @pytest.mark.parametrize(
        "code", ["function go() { App.save(); save(); }\ngo();", "App.save(); save();"]
    )
    def test_a_method_does_not_hide_another_function(
        self, tmp_path, kind, code
    ) -> None:
        """`save` comes from a path CBM cannot follow, next to a linked App.save."""
        write(
            tmp_path,
            {
                "api.js": "export function save() {}\nexport function ping() {}\n",
                "user.js": 'import { ping } from "./api.js";\nping();\n',
            },
        )
        head = 'import { save } from "@x/y";\nconst App = {\n  save() {},\n};\n'
        report = self._ask(tmp_path, kind, head + code, "save")
        status = {match.node.id: match.status for match in report.matches}
        assert status.pop("api.save") == "unknown"
        assert list(status.values()) == ["affected"]

    def test_the_call_next_to_a_linked_method_is_listed(self, tmp_path) -> None:
        write(tmp_path, {"api.js": "export function save() {}\n"})
        code = (
            "const App = {\n  save() {},\n};\n"
            "function go() {\n  App.save();\n  save();\n}\ngo();"
        )
        report = self._ask(tmp_path, "script", code, "api.save")
        assert "app.js:8" in places(report)


class TestCalledFromOutside:
    """No caller and nobody names it, but something outside may call it."""

    @pytest.mark.parametrize(
        "files, name, code",
        [
            ({"app/api/x/route.ts": "export function GET() {}\n"}, "GET", "file"),
            ({"m.py": "def handler():\n    pass\n"}, "handler", "file"),
            ({"m.py": "@app.get('/x')\ndef _read():\n    pass\n"}, "_read", "deco"),
            (
                {"m.ts": "@Component({})\nclass P {\n  ngOnInit() {\n  }\n}\n"},
                "ngOnInit",
                "deco",
            ),
            (
                {
                    "a.py": "import m\n",
                    "m.py": "from http.server import BaseHTTPRequestHandler\n\n\n"
                    "class H(BaseHTTPRequestHandler):\n"
                    "    def do_GET(self):\n        pass\n",
                },
                "do_GET",
                "outside_base",
            ),
            (
                {
                    "a.py": "import m\n",
                    "m.py": "from langchain.tools import BaseTool\n\n\n"
                    "class Search(BaseTool):\n    def _run(self):\n        pass\n",
                },
                "_run",
                "outside_base",
            ),
            (
                {
                    "a.py": "import m\n",
                    "m.py": "import nn\n\n\nclass Printer(nn.Printer):\n"
                    "    def _emit(self):\n        pass\n",
                },
                "_emit",
                "outside_base",
            ),
            (
                {
                    "page.tsx": "export function Page() {}\n",
                    "app.tsx": 'const P = lazy(() => import("./page"))\n',
                },
                "Page",
                "file_loaded_whole",
            ),
            (
                {
                    "index.ts": 'export * from "./lib"\n',
                    "lib.ts": "export function a() {}\n",
                },
                "a",
                "file_not_imported",
            ),
        ],
    )
    def test_unknown_with_the_reason(self, tmp_path, files, name, code) -> None:
        report = ask(tmp_path, files, name)
        assert_not_reassuring(report)
        assert [c for c in codes(report) if c.startswith(code)], codes(report)


class TestUnreadFiles:
    def test_kinds_reasons_and_what_is_left_out(self, tmp_path) -> None:
        files = {
            "app.ts": "export function a() {}\n",
            "index.html": "<p>",
            "lib/main.dart": "void main() {}",
            "bad.py": "def broken(:\n",
            "style.css": "a {}",
            "readme.md": "a",
            "node_modules/x/x.html": "<p>",
            ".hidden/x.html": "<p>",
            "docs/function-map/index.html": "<p>a()</p>",
        }
        graph = build(write(tmp_path, files))
        unread = graph.metadata["unread"]
        assert {path: info["reason"] for path, info in unread.items()} == {
            "bad.py": "syntax_error",
            "index.html": "not_in_sources",
            "lib/main.dart": "unsupported",
        }
        assert all(len(info["hash"]) == 16 for info in unread.values())

    def test_code_the_config_does_not_cover_is_searched_but_excludes_hold(
        self, tmp_path
    ) -> None:
        files = {
            "src/lib.py": "def _run():\n    pass\n",
            "scripts/go.py": "import lib\n\nlib._run()\n",
            "old/go.py": "import lib\n\nlib._run()\n",
        }
        write(tmp_path, files)
        source = SourceConfig(path="src", exclude=["old"])
        config = Config(sources=[source], project_root=tmp_path)
        graph = GraphBuilder(config, use_cache=False).build()
        unread = graph.metadata["unread"]
        assert unread["scripts/go.py"]["reason"] == "not_in_sources"
        assert list(unread) == ["scripts/go.py"]
        report = QueryEngine(graph).impact_report("_run")
        assert_not_reassuring(report)
        assert places(report) == ["scripts/go.py:3"]

    def test_a_name_in_a_file_with_a_syntax_error(self, tmp_path) -> None:
        files = {
            "main.py": "import lib\n",
            "lib.py": "def save():\n    pass\n",
            "bad.py": "from lib import save\n\nrun(save)\ndef broken(:\n",
        }
        report = ask(tmp_path, files, "save")
        assert_not_reassuring(report)
        assert places(report) == ["bad.py:3"]

    def test_a_file_too_large_to_search_is_listed_and_blocks_none_found(
        self, tmp_path, monkeypatch
    ) -> None:
        monkeypatch.setattr("codebase_map.graph.mentions._MAX_BYTES", 50)
        files = {**TestNoneFound.TS, "big.html": "x" * 60}
        report = ask(tmp_path, files, "dead")
        assert_not_reassuring(report)
        assert codes(report) == {"not_searched"}
        assert report.unread == {
            "total": 1,
            "by_type": {".html": 1},
            "not_searched": ["big.html"],
        }

    @pytest.mark.skipif(
        os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0,
        reason="needs a file its owner cannot open",
    )
    @pytest.mark.parametrize("name", ["use.ts", "use.html", "pages/use.html"])
    def test_what_cannot_be_opened_blocks_none_found(self, tmp_path, name) -> None:
        write(tmp_path, {**TestNoneFound.TS, name: 'import { dead } from "./lib"\n'})
        locked = tmp_path / name.split("/")[0]
        locked.chmod(0)
        try:
            graph = build(tmp_path)
        finally:
            locked.chmod(0o755)
        report = QueryEngine(graph).impact_report("dead")
        assert_not_reassuring(report)
        assert codes(report) == {"not_searched"}
        assert name.split("/")[0] in report.to_text()

    def test_many_open_comments_take_no_longer_than_their_size(self, tmp_path) -> None:
        page = "/* " * 60_000 + "save <!--" * 30_000
        started = time.process_time()
        report = ask(tmp_path, {**TestMentioned.LIB, "a.html": page}, "save")
        assert places(report) == ["a.html:1"]
        assert time.process_time() - started < 2

    def test_a_syntax_error_is_reported_again_on_a_cached_build(self, tmp_path) -> None:
        write(tmp_path, {"bad.py": "def broken(:\n", "m.py": "def a(): pass\n"})
        first = build(tmp_path, use_cache=True)
        second = build(tmp_path, use_cache=True)
        assert second.metadata["cache_stats"]["cached"] == 1
        for key in ("unread", "mentions", "files"):
            assert first.metadata[key] == second.metadata[key]
        assert second.metadata["unread"]["bad.py"]["reason"] == "syntax_error"

    def test_a_cache_of_an_older_version_is_rebuilt(self, tmp_path) -> None:
        write(tmp_path, TestNoneFound.TS)
        build(tmp_path, use_cache=True)
        cache = tmp_path / ".codebase-map-cache.json"
        data = json.loads(cache.read_text(encoding="utf-8"))
        for entry in data["files"].values():
            entry["hash"] = entry["hash"].rpartition(":")[2]
            for node in entry["nodes"]:
                node["metadata"].pop("exported", None)
        cache.write_text(json.dumps(data), encoding="utf-8")
        graph = build(tmp_path, use_cache=True)
        assert graph.metadata["cache_stats"]["cached"] == 0
        assert graph.nodes["lib.dead"].metadata["exported"] is True


class TestOldMap:
    def test_no_caller_is_unknown_and_asks_for_a_new_map(self, tmp_path) -> None:
        graph = build(write(tmp_path, TestNoneFound.TS))
        data = graph.to_dict()
        for key in ("unread", "mentions"):
            del data["metadata"][key]
        engine = QueryEngine(Graph.from_dict(data))
        report = engine.impact_report("dead")
        assert_not_reassuring(report)
        assert codes(report) == {"old_map"}
        assert "codebase-map generate" in report.to_text()
        assert engine.impact_report("used").status == "affected"
        assert_not_reassuring(engine.impact_report("missing"))


class TestListThatGoesOn:
    """An affected function that is named elsewhere may have users as well."""

    FILES = {
        "db.js": "function insert() {}\nmodule.exports = { insert }\n",
        "ctl.js": 'const { insert } = require("./db")\nfunction add(c) {\n'
        "  insert(c)\n}\nmodule.exports = { add }\n",
        "main.js": 'const { add } = require("./ctl")\nipcMain.handle("add", add)\n',
    }

    def test_text_and_json_say_so(self, tmp_path) -> None:
        report = ask(tmp_path, self.FILES, "insert")
        assert report.status == "affected"
        assert report.matches[0].affected == ["ctl.add"]
        data = report.to_dict()
        assert data["may_be_incomplete"] is True
        assert data["matches"][0]["may_be_incomplete"] is True
        assert data["matches"][0]["open_ends"] == [
            {
                "id": "ctl.add",
                "from_outside": False,
                "total": 1,
                "at": ["main.js:2"],
            }
        ]
        assert "?? ctl.add: main.js:2" in report.to_text()

    def test_a_list_that_is_complete(self, tmp_path) -> None:
        data = ask(tmp_path, TestNoneFound.TS, "used").to_dict()
        assert data["may_be_incomplete"] is False
        assert ask(tmp_path, TestNoneFound.TS, "dead").to_dict()[
            "may_be_incomplete"
        ] is (False)

    PY_ROUTE = {
        "main.py": "from fastapi import FastAPI\nfrom db import insert\n\n"
        'app = FastAPI()\n\n\n@app.post("/orders")\ndef add():\n    insert()\n',
        "db.py": "def insert():\n    pass\n",
    }
    NEXT_ROUTE = {
        "app/api/orders/route.ts": 'import { insert } from "../../../lib/db"\n\n'
        "export async function POST() {\n  insert()\n}\n",
        "lib/db.ts": "export function insert() {}\n",
    }
    PLAIN = {
        "main.py": "from db import insert\n\n\ndef add():\n    insert()\n\n\nadd()\n",
        "db.py": "def insert():\n    pass\n",
    }

    @pytest.mark.parametrize("files", [PY_ROUTE, NEXT_ROUTE])
    def test_a_caller_that_a_framework_calls(self, tmp_path, files) -> None:
        report = ask(tmp_path, files, "insert")
        assert report.status == "affected"
        (end,) = report.matches[0].open_ends
        assert end["from_outside"] is True and end["total"] == 0
        assert f"?? {end['id']}: a framework may call it" in report.to_text()

    @pytest.mark.parametrize(
        "files, rated",
        [(FILES, False), (PY_ROUTE, False), (NEXT_ROUTE, False), (PLAIN, True)],
    )
    def test_the_mcp_tool_rates_only_a_complete_list(
        self, tmp_path, files, rated
    ) -> None:
        pytest.importorskip("mcp")
        from mcp_server.tools import impact as tool

        path = tmp_path / "graph.json"
        graph = build(write(tmp_path, files))
        path.write_text(json.dumps(graph.to_dict()), encoding="utf-8")
        arguments = {"name": "insert", "graph_file": str(path)}
        text = asyncio.run(tool.handle(arguments))[0].text
        assert ("Low risk" in text) is rated
        assert ("Not rated" in text) is not rated


class TestCommandLine:
    @pytest.fixture()
    def graph_file(self, tmp_path: Path) -> str:
        files = {
            **TestNoneFound.TS,
            "page.ts": "export function Page() {}\n",
        }
        path = tmp_path / "graph.json"
        graph = build(write(tmp_path, files))
        path.write_text(json.dumps(graph.to_dict()), encoding="utf-8")
        return str(path)

    @pytest.mark.parametrize(
        "name, status, start",
        [
            ("used", "affected", "[AFFECTED]"),
            ("dead", "none_found", "[NONE FOUND]"),
            ("Page", "unknown", "[UNKNOWN]"),
            ("nowhere", "unknown", "[UNKNOWN]"),
        ],
    )
    def test_text_and_json_agree_and_exit_zero(
        self, graph_file, capsys, name, status, start
    ) -> None:
        assert main(["impact", name, "-f", graph_file]) == 0
        text = capsys.readouterr().out
        assert text.startswith(start)
        assert "[OK]" not in text
        assert main(["impact", name, "-f", graph_file, "--json"]) == 0
        data = json.loads(capsys.readouterr().out)
        assert data["status"] == status
        assert data["query"] == name

    @pytest.mark.parametrize("command", ["impact", "query", "search", "summary"])
    @pytest.mark.parametrize("content", [None, "not json", "[]"])
    def test_no_map_yet(self, tmp_path, capsys, command, content) -> None:
        path = tmp_path / "graph.json"
        if content is not None:
            path.write_text(content, encoding="utf-8")
        names = [] if command == "summary" else ["x"]
        assert main([command, *names, "-f", str(path)]) == 1
        output = capsys.readouterr()
        assert output.out == ""
        assert "codebase-map generate" in output.err
        assert output.err.count("\n") == 1

    def test_none_found_claims_only_what_was_seen(self, graph_file, capsys) -> None:
        main(["impact", "dead", "-f", graph_file])
        text = capsys.readouterr().out
        assert "did not recognise any use of this function" in text
        assert "found no use" not in text

    @pytest.mark.parametrize(
        "name, start, risk",
        [
            ("used", "[AFFECTED]", True),
            ("dead", "[NONE FOUND]", False),
            ("nowhere", "[UNKNOWN]", False),
        ],
    )
    def test_the_mcp_tool_gives_the_same_answer(
        self, graph_file, capsys, name, start, risk
    ) -> None:
        pytest.importorskip("mcp")
        from mcp_server.tools import impact as tool

        arguments = {"name": name, "graph_file": graph_file}
        text = asyncio.run(tool.handle(arguments))[0].text
        main(["impact", name, "-f", graph_file])
        assert text.startswith(start)
        assert text.startswith(capsys.readouterr().out.rstrip())
        assert ("Risk at depth" in text) is risk
        assert "safe" not in text

    def test_the_mcp_tool_does_not_rate_a_list_that_may_be_short(
        self, tmp_path
    ) -> None:
        pytest.importorskip("mcp")
        from mcp_server.tools import impact as tool

        files = {**TestNoneFound.TS, "page.html": '<b onclick="used()">'}
        path = tmp_path / "graph.json"
        graph = build(write(tmp_path, files))
        path.write_text(json.dumps(graph.to_dict()), encoding="utf-8")
        arguments = {"name": "used", "graph_file": str(path)}
        text = asyncio.run(tool.handle(arguments))[0].text
        assert "Not rated" in text and "Low risk" not in text


class TestFeaturesImpact:
    BEFORE = {"lib.ts": "export function a() {}\n", "index.html": "<p>", "b.vue": "b"}

    def _changes(self, tmp_path: Path, after: dict[str, str]) -> dict:
        store = FeatureStore()
        store.upsert_feature("home", "Home", ["index.html", "lib.ts"])
        old = build(write(tmp_path / "old", self.BEFORE))
        new = build(write(tmp_path / "new", after))
        return compute_impact(store, old, new)

    def test_unread_files_that_changed_are_listed(self, tmp_path) -> None:
        after = {"lib.ts": self.BEFORE["lib.ts"], "index.html": "<b>", "c.php": "c"}
        data = self._changes(tmp_path, after)
        found = [(e["path"], e["change"], e["owners"]) for e in data["unread_changes"]]
        assert found == [
            ("b.vue", "removed", []),
            ("c.php", "added", []),
            ("index.html", "modified", ["home"]),
        ]
        text = format_impact_text(data)
        assert "Changed, not read: index.html  (modified; in: home;" in text

    def test_a_file_that_stops_parsing_counts(self, tmp_path) -> None:
        old = build(write(tmp_path / "old", {"m.py": "def a(): pass\n"}))
        new = build(write(tmp_path / "new", {"m.py": "def a(: pass\n"}))
        data = compute_impact(FeatureStore(), old, new)
        assert [e["reason"] for e in data["unread_changes"]] == ["syntax_error"]

    def test_nothing_changed(self, tmp_path) -> None:
        data = self._changes(tmp_path, self.BEFORE)
        assert data["unread_changes"] == []
        assert "not read" not in format_impact_text(data)

    def test_an_old_snapshot_is_not_taken_for_no_change(self, tmp_path) -> None:
        old = build(write(tmp_path / "old", self.BEFORE))
        new = build(write(tmp_path / "new", self.BEFORE))
        del old.metadata["unread"]
        data = compute_impact(FeatureStore(), old, new)
        assert data["unread_changes"] is None
        assert "does not record the files" in format_impact_text(data)


def test_the_result_does_not_depend_on_where_or_how_often_it_is_built(
    tmp_path,
) -> None:
    files = {**TestMentioned.LIB, "a.html": "save()", "z.html": "other() save()"}
    first = build(write(tmp_path / "one", files)).metadata
    second = build(write(tmp_path / "two", files)).metadata
    assert first["mentions"] == second["mentions"]
    assert first["unread"] == second["unread"]


# HC-AI | ticket: FDD-TOOL-CODEMAP
REPO = Path(__file__).resolve().parents[2]
COMMANDS = sorted(
    path.relative_to(REPO).as_posix()
    for folder in ("plugins", "integrations", "claude-plugins-repo")
    for pattern in ("agent-impact.md", "cbm-impact.md")
    for path in (REPO / folder).rglob(pattern)
)


def test_every_copy_of_the_commands_is_checked() -> None:
    assert len(COMMANDS) == 5


@pytest.mark.parametrize("path", COMMANDS)
def test_the_commands_rate_only_a_list_that_was_found(path) -> None:
    text = (REPO / path).read_text(encoding="utf-8")
    for status in ("[AFFECTED]", "[NONE FOUND]", "[UNKNOWN]"):
        assert status in text
    assert "only for `[AFFECTED]`" in text
    assert "Safe local change" not in text
    assert "≤ 10" not in text


# HC-AI | ticket: FDD-TOOL-CODEMAP
class TestTemplateLiteralInAnother:
    """The text of an inner literal opens no comment and no string."""

    TEXTS = ["a", "it's", 'say " a', "{ // a", "/* a", "a // b", "} it's"]
    USES = {
        "after it": "later(`<i>${x ? `%s` : ''}</i>`, save);",
        "after it, with a string": "later(`${x ? `%s` : ''}`, save, 'a', \"b\");",
        "on the next line": "later(`${x ? `%s` : ''}\n`);\nlater(save, 'a');",
        "in its code": "later(`${x ? `%s` : pick(save, 'a')}`);",
        "after a comment with a backtick": (
            "later(`${x /* a ` b */ ? `%s` : ''}`, save, `c`);"
        ),
        "in the code of the inner one": "later(`${x ? `%s ${pick(save)}` : ''}`);",
    }

    def _status(self, root: Path, code: str, name: str = "save") -> str:
        files = {
            "main.js": 'import { go } from "./app.js";\ngo();\n',
            "lib.js": "export function run() {}\n",
            "app.js": (
                'import * as lib from "./lib.js";\n'
                f"export function go(x) {{\n{code}\n}}"
                "\n/* it's */\nfunction save() {\n  return 1;\n}\n"
            ),
        }
        report = ask(root, files, name)
        return "open" if report.may_be_incomplete else report.status

    @pytest.mark.parametrize("text", TEXTS)
    @pytest.mark.parametrize("use", USES)
    def test_a_use_is_seen(self, tmp_path: Path, use: str, text: str) -> None:
        assert self._status(tmp_path, self.USES[use] % text) == "open"

    @pytest.mark.parametrize("text", TEXTS)
    @pytest.mark.parametrize(
        "after", ["", " // save", " /* save */", " log('save it');"]
    )
    def test_no_use_is_made_up(self, tmp_path: Path, text: str, after: str) -> None:
        code = f"later(`<i>${{x ? `{text}` : ''}}</i>`);{after}"
        assert self._status(tmp_path, code) == "none_found"

    def test_an_escaped_backtick_opens_nothing(self, tmp_path: Path) -> None:
        code = "log(`\\`npm x\\` may save time`, `${x}`);"
        assert self._status(tmp_path, code) == "none_found"
        code = "later(`${x ? `it's \\\\` : ''}`, save, 'a');"
        assert self._status(tmp_path, code) == "open"

    @pytest.mark.parametrize("text", TEXTS)
    def test_a_file_used_as_a_value(self, tmp_path: Path, text: str) -> None:
        code = f"later(`${{x ? `{text} ${{pick(lib)}}` : ''}}`);"
        assert self._status(tmp_path, code, "run") == "open"
