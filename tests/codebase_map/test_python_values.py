# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-103: a Python function that is handed on instead of called.

`Depends(get_db)`, `{"a": on_a}` and `load = cache(_load)` name a function without
calling it. Each case says which edges CBM has to find, or that there is none: a
link to the wrong function is worse than "unknown".
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from codebase_map.config import Config, SourceConfig
from codebase_map.features import FeatureMap, FeatureStore
from codebase_map.graph.builder import GraphBuilder
from codebase_map.graph.impact import NodeImpact
from codebase_map.graph.models import EdgeType, Graph, NodeType
from codebase_map.graph.query import QueryEngine
from codebase_map.graph.snapshot_diff import SnapshotDiff

LIB = {"lib.py": "def save(*args):\n    pass\n\n\ndef load(*args):\n    pass\n"}


def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def build(root: Path, files: dict[str, str], use_cache: bool = False) -> Graph:
    config = Config.auto_detect(write(root, files))
    return GraphBuilder(config, use_cache=use_cache).build()


def users(graph: Graph, target: str) -> set[str]:
    """Ids of what calls or hands on ``target``, and files whose top level does."""
    found = {
        edge.source
        for edge in graph.edges
        if edge.target == target and edge.edge_type is not EdgeType.IMPORTS
    }
    for path, info in graph.metadata["files"].items():
        if target in info.get("calls", ()):
            found.add(path)
    return found


def answer(graph: Graph, node_id: str) -> NodeImpact:
    return QueryEngine(graph).impact_report(node_id).matches[0]


class TestHandedOn:
    @pytest.mark.parametrize(
        "code, open_places",
        [
            ("Depends(save)", 0),
            ("Button(command=save)", 0),
            ('st.button("x", on_click=save)', 0),
            ("Thread(target=save).start()", 0),
            ("first = sorted(rows, key=save)", 0),
            ("executor.submit(save, 1)", 0),
            ("run(lambda: save)", 0),
            ("run(*[save], **{'key': save})", 0),
            ("obj.handler = save", 0),
            ('REGISTRY["a"] = save', 0),
            # Who gets it from here is not known, so the place keeps its warning
            ("list(map(save, rows))", 0),
            ("partial(save, 1)", 0),
            ("tools = [save]", 1),
            ("tools = (1, save)", 1),
            ("tools = {save}", 1),
            ('tools = {"a": save}', 1),
            ('tools = {"a": {"b": [save]}}', 1),
            ("handler = save", 1),
            ("handler: object = save", 1),
            ("handler = save if rows else None", 1),
            ("handler = given or save", 1),
            ("return save", 1),
            ("return [save, 1]", 1),
            ("yield save", 1),
            ("for item in (save, 1):\n        item()", 1),
        ],
    )
    def test_every_way_to_hand_a_function_on(self, tmp_path, code, open_places) -> None:
        files = {
            **LIB,
            "app.py": "from lib import save\n\nREGISTRY = {}\n\n\n"
            f"def go(rows):\n    {code}\n",
        }
        graph = build(tmp_path, files)
        assert users(graph, "lib.save") == {"app.go"}
        edge = next(
            e
            for e in graph.edges
            if e.target == "lib.save" and e.edge_type is EdgeType.CALLS
        )
        assert edge.metadata == {"via": "value"}
        assert answer(graph, "lib.save").mentions["total"] == open_places

    @pytest.mark.parametrize(
        "header, value",
        [
            ("from lib import save", "save"),
            ("from lib import save as keep", "keep"),
            ("import lib", "lib.save"),
            ("import lib as tools", "tools.save"),
        ],
    )
    def test_through_each_kind_of_import(self, tmp_path, header, value) -> None:
        files = {**LIB, "app.py": f"{header}\n\nurls = [path('', {value})]\n"}
        assert users(build(tmp_path, files), "lib.save") == {"app.py"}

    def test_through_a_package(self, tmp_path) -> None:
        files = {
            "shop/__init__.py": "from .views import listing\n",
            "shop/views.py": "def listing():\n    pass\n\n\ndef create():\n    pass\n",
            "shop/urls.py": "from . import views\n\nurls = [path('', views.create)]\n",
            "shop/sub/__init__.py": "",
            "shop/sub/a.py": "from ..views import create\n\n\ndef a():\n"
            "    run(create)\n",
            "main.py": "import shop.views\nfrom shop import listing\n\n\ndef go():\n"
            "    run(listing)\n    run(shop.views.create)\n",
        }
        graph = build(tmp_path, files)
        assert users(graph, "shop.views.listing") == {"main.go"}
        assert users(graph, "shop.views.create") == {
            "shop/urls.py",
            "shop.sub.a.a",
            "main.go",
        }

    def test_an_import_inside_a_function(self, tmp_path) -> None:
        code = "def go():\n    from lib import save\n\n    run(save)\n\n\n"
        code += "def other(save):\n    run(save)\n"
        graph = build(tmp_path, {**LIB, "app.py": code})
        assert users(graph, "lib.save") == {"app.go"}

    def test_default_values_and_annotated(self, tmp_path) -> None:
        code = (
            "from typing import Annotated\nfrom lib import load, save\n\n\n"
            "def a(db=Depends(save)):\n    pass\n\n\n"
            "def b(save=Depends(save)):\n    return save\n\n\n"
            "def c(db: Annotated[int, Depends(save)]):\n    pass\n\n\n"
            "def d(key=save, *, other=load):\n    pass\n"
        )
        graph = build(tmp_path, {**LIB, "app.py": code})
        assert users(graph, "lib.save") == {"app.a", "app.b", "app.c", "app.d"}
        assert users(graph, "lib.load") == {"app.d"}

    def test_methods(self, tmp_path) -> None:
        code = (
            "class Form:\n"
            "    def show(self):\n        Button(command=self.save)\n\n"
            "    @classmethod\n    def make(cls):\n        run(cls.check)\n\n"
            "    def save(self):\n        pass\n\n"
            "    @staticmethod\n    def check():\n        pass\n\n"
            "    def nested(self):\n        def inner():\n"
            "            run(self.save)\n        inner()\n\n\n"
            "def go():\n    run(Form.check)\n"
        )
        graph = build(tmp_path, {"app.py": code})
        assert users(graph, "app.Form.save") == {"app.Form.show", "app.Form.nested"}
        assert users(graph, "app.Form.check") == {"app.Form.make", "app.go"}

    def test_a_class_is_handed_on_too(self, tmp_path) -> None:
        code = "class Row:\n    pass\n\n\ndef go(db):\n    return db.query(Row)\n"
        assert users(build(tmp_path, {"app.py": code}), "app.Row") == {"app.go"}

    def test_in_a_class_body_and_a_decorator(self, tmp_path) -> None:
        code = (
            "from lib import load, save\n\n\n"
            "@register(save)\nclass Form:\n"
            "    actions = [load]\n\n"
            "    def clean(self):\n        pass\n\n"
            "    steps = [clean]\n\n\n"
            "@retry(on_error=load)\ndef go():\n    pass\n"
        )
        graph = build(tmp_path, {**LIB, "app.py": code})
        assert users(graph, "lib.load") == {"app.Form", "app.go"}
        assert users(graph, "app.Form.clean") == {"app.Form"}


class TestNotLinked:
    """The name is there, but it does not surely mean the function."""

    @pytest.mark.parametrize(
        "code",
        [
            "def go(save):\n    run(save)",
            "def go(*save):\n    run(save)",
            "def go():\n    save = 1\n    run(save)",
            "def go():\n    run(save)\n    save = 1",
            "def go(rows):\n    for save in rows:\n        run(save)",
            "def go(rows):\n    return [run(save) for save in rows]",
            "def go(rows):\n    return {save: [save] for save in rows}",
            "def go():\n    run(lambda save: [save])",
            "def go():\n    with open('x') as save:\n        run(save)",
            "def go():\n    try:\n        a()\n    except E as save:\n        r(save)",
            "def go():\n    if (save := 1):\n        run(save)",
            "def go():\n    a, (save, b) = 1, (2, 3)\n    run(save)",
            "def go():\n    def save():\n        pass\n\n    run(save)",
            "def go():\n    class save:\n        pass\n\n    run(save)",
            "def go():\n    from other import save\n\n    run(save)",
            "def go():\n    import other as save\n\n    run(save)",
            "def outer():\n    save = 1\n\n    def go():\n        run(save)",
            "def outer():\n    save = 1\n\n    def go():\n"
            "        nonlocal save\n        run(save)",
            "def go():\n    global save\n    save = 1\n\n\ndef b():\n    run(save)",
            "save = 1\nrun(save)",
            "for save in ():\n    run(save)",
            "del save\nrun(save)",
            "try:\n    from fast import save\nexcept ImportError:\n    pass\nrun(save)",
            "from fast import *\n\nrun(save)",
        ],
    )
    def test_a_name_with_another_meaning(self, tmp_path, code) -> None:
        text = f"def save():\n    pass\n\n\n{code}\n"
        assert users(build(tmp_path, {"app.py": text}), "app.save") == set()

    @pytest.mark.skipif(sys.version_info < (3, 12), reason="newer syntax")
    @pytest.mark.parametrize(
        "code",
        [
            "def go(x):\n    match x:\n        case [save]:\n            run(save)",
            "def go(x):\n    match x:\n        case {**save}:\n            run(save)",
            "def go(x):\n    match x:\n        case 1 as save:\n            run(save)",
            "def go[save](x):\n    run(save)",
            "type Pair = tuple[save, save]",
        ],
    )
    def test_newer_syntax(self, tmp_path, code) -> None:
        text = f"def save():\n    pass\n\n\n{code}\n"
        assert users(build(tmp_path, {"app.py": text}), "app.save") == set()

    @pytest.mark.parametrize(
        "code",
        [
            "def go(x: Save) -> Save:\n    y: Save = x",
            "def go(x: Dict[str, Save], y: Callable[[Save], Save]):\n    pass",
            "def go(x):\n    return cast(Save, x)",
            'T = TypeVar("T", bound=Save)',
            'T = TypeVar("T", Save, int)',
            'Row = NamedTuple("Row", [("a", Save)])',
            "Table = Dict[str, Save]",
            'def go():\n    run("Save")',
            '__all__ = ["Save"]',
            "def go():\n    '''run(Save)'''\n    # run(Save)",
        ],
    )
    def test_types_and_text(self, tmp_path, code) -> None:
        text = f"class Save:\n    pass\n\n\n{code}\n"
        assert users(build(tmp_path, {"app.py": text}), "app.Save") == set()

    @pytest.mark.parametrize(
        "files, target",
        [
            # the package has the same function name
            ({**LIB, "app.py": "from redis import save\n\nrun(save)\n"}, "lib.save"),
            # a module of the project has the name of the package
            (
                {
                    "app/__init__.py": "",
                    "app/redis.py": "def save():\n    pass\n",
                    "app/main.py": "from redis import save\n\nrun(save)\n",
                },
                "app.redis.save",
            ),
            (
                {
                    "app/redis.py": "import redis\n\n\ndef save():\n    pass\n",
                    "app/main.py": "from redis import save\n\nrun(save)\n",
                },
                "app.redis.save",
            ),
            (
                {
                    "app/json.py": "def dumps():\n    pass\n",
                    "app/main.py": "import json\n\nrun(json.dumps)\n",
                },
                "app.json.dumps",
            ),
            # two files can be meant
            (
                {
                    "utils.py": "def save():\n    pass\n",
                    "app/utils.py": "def save():\n    pass\n",
                    "app/main.py": "from utils import save\n\nrun(save)\n",
                },
                "utils.save",
            ),
            # two definitions in the other file
            (
                {
                    "lib.py": "def save():\n    pass\n\n\ndef save():\n    pass\n",
                    "app.py": "from lib import save\n\nrun(save)\n",
                },
                "lib.save",
            ),
            (
                {
                    "lib.py": "def save():\n    pass\n\n\nsave = other()\n",
                    "app.py": "import lib\n\nrun(lib.save)\n",
                },
                "lib.save",
            ),
            # above the folder that is scanned
            ({**LIB, "app.py": "from ..lib import save\n\nrun(save)\n"}, "lib.save"),
        ],
    )
    def test_from_somewhere_else(self, tmp_path, files, target) -> None:
        graph = build(tmp_path, files)
        assert users(graph, target) == set()
        assert answer(graph, target).status != "none_found"

    @pytest.mark.parametrize(
        "body",
        [
            "def go(self):\n        self.save = 1\n        run(self.save)",
            "def go(self, other):\n        run(other.save)",
            "def go(self):\n        self = other()\n        run(self.save)",
            "@staticmethod\n    def go(self):\n        run(self.save)",
            "def go(self):\n        def inner(self):\n            run(self.save)",
            "def go(self):\n        run(self.api.save)",
            "def go(self):\n        run(super().save)",
            "def go(self):\n        run(save)",
            "items = [run(save) for x in y]",
            "def __enter__(self):\n        self.save = 1\n\n"
            "    def go(self):\n        run(self.save)",
        ],
    )
    def test_a_method_that_may_be_another(self, tmp_path, body) -> None:
        text = f"class Form:\n    def save(self):\n        pass\n\n    {body}\n"
        graph = build(tmp_path, {"app.py": text})
        assert users(graph, "app.Form.save") == set()

    def test_a_place_that_is_not_linked_is_still_mentioned(self, tmp_path) -> None:
        code = "from lib import save\n\n\ndef go(form):\n    run(save)\n"
        code += "    run(form.save)\n"
        files = {
            **LIB,
            "forms.py": "class Form:\n    def save(self):\n        pass\n",
            "app.py": code,
        }
        graph = build(tmp_path, files)
        assert users(graph, "lib.save") == {"app.go"}
        form = answer(graph, "forms.Form.save")
        assert form.status == "unknown"
        assert form.mentions["at"] == ["app.py:6"]

    def test_two_names_on_one_line(self, tmp_path) -> None:
        code = (
            "from lib import save\n\n\ndef go(form):\n    run('é', save, form.save)\n"
        )
        graph = build(
            tmp_path,
            {
                **LIB,
                "forms.py": "class Form:\n    def save(self):\n        pass\n",
                "app.py": code,
            },
        )
        assert users(graph, "lib.save") == {"app.go"}
        assert answer(graph, "forms.Form.save").status == "unknown"


class TestWrapped:
    @pytest.mark.parametrize(
        "value",
        [
            "_load",
            "st.cache_data(_load)",
            "st.cache_data(ttl=60)(_load)",
            "retry(3)(_load)",
            "partial(_load, 1)",
            "partial(func=_load)",
            "log(cache(_load))",
        ],
    )
    def test_a_call_runs_the_function_inside(self, tmp_path, value) -> None:
        files = {
            "data.py": f"def _load(x=1):\n    pass\n\n\nload = {value}\n\n\n"
            "def here():\n    load()\n",
            "app.py": "from data import load\n\n\ndef go():\n    load()\n",
            "other.py": "import data\n\n\ndef go():\n    data.load()\n",
            "third.py": "from data import load as get\n\nget()\n",
            "shadow.py": "from data import load\n\n\ndef go(load):\n    load()\n",
        }
        graph = build(tmp_path, files)
        expected = {"data.py", "data.here", "app.go", "other.go", "third.py"}
        assert users(graph, "data._load") == expected
        assert "data.load" not in graph.nodes

    def test_in_a_class(self, tmp_path) -> None:
        code = (
            "def _load(x):\n    pass\n\n\n"
            "class Api:\n    load = staticmethod(_load)\n    raw = _load\n\n"
            "    def go(self):\n        self.load(1)\n\n"
            "    def more(self):\n        run(self.raw)\n\n\n"
            "def free():\n    Api.load(1)\n"
        )
        graph = build(tmp_path, {"app.py": code})
        assert users(graph, "app._load") == {
            "app.Api",
            "app.Api.go",
            "app.Api.more",
            "app.free",
        }

    @pytest.mark.parametrize(
        "code",
        [
            "load = compose(_load, _more)",
            "load = [_load]",
            "load = cache(_load)\nload = 1",
            "if x:\n    load = cache(_load)\nelse:\n    load = None",
            "load = cache(_load)\n\n\ndef change():\n    global load\n    load = 1",
        ],
    )
    def test_not_when_it_may_be_something_else(self, tmp_path, code) -> None:
        text = "def _load():\n    pass\n\n\ndef _more():\n    pass\n\n\n"
        text += f"{code}\n\n\ndef go():\n    load()\n"
        graph = build(tmp_path, {"app.py": text})
        assert users(graph, "app._load") == {"app.py"}
        # ... and the answer says that it may not be all
        assert answer(graph, "app._load").may_be_incomplete

    def test_a_method_without_a_node_is_no_caller(self, tmp_path) -> None:
        code = "def _log():\n    pass\n\n\nlog = cache(_log)\n\n\nclass A:\n"
        code += "    @log()\n    def __call__(self):\n        run(_log)\n"
        graph = build(tmp_path, {"app.py": code})
        assert users(graph, "app._log") == {"app.py"}
        assert answer(graph, "app._log").may_be_incomplete

    def test_wrapped_under_its_own_name(self, tmp_path) -> None:
        files = {
            "lib.py": "def save():\n    pass\n\n\nsave = cache(save)\n",
            "app.py": "from lib import save\n\n\ndef go():\n    run(save)\n",
        }
        assert users(build(tmp_path, files), "lib.save") == {"lib.py", "app.go"}

    def test_overloads_and_setters_are_one_function(self, tmp_path) -> None:
        code = (
            "@overload\ndef save(x: int): ...\n@overload\ndef save(x: str): ...\n"
            "def save(x):\n    pass\n\n\n"
            "class Cart:\n    @property\n    def total(self):\n        return 1\n\n"
            "    @total.setter\n    def total(self, value):\n        pass\n\n"
            "    def show(self):\n        run(self.total)\n\n\n"
            "def go():\n    run(save)\n"
        )
        graph = build(tmp_path, {"app.py": code})
        assert users(graph, "app.save") == {"app.go"}
        assert users(graph, "app.Cart.total") == {"app.Cart.show"}

    def test_a_wrapped_function_that_is_handed_on_is_a_mention(self, tmp_path) -> None:
        # `router` is made of `auth` but is no function: no link, no silence either
        files = {
            "app.py": "def auth():\n    pass\n\n\nrouter = Router(auth)\n",
            "main.py": "from app import router\n\n\ndef go(server):\n"
            "    server.include(router)\n",
        }
        graph = build(tmp_path, files)
        assert users(graph, "app.auth") == {"app.py"}
        assert answer(graph, "app.auth").mentions["at"] == ["main.py:5"]


class TestKept:
    """Functions in a table: whoever reads the table may call them."""

    @pytest.mark.parametrize(
        "header, use",
        [
            ("from table import HANDLERS", "HANDLERS[key]()"),
            ("from table import HANDLERS as H", "H[key]()"),
            ("import table", "table.HANDLERS[key]()"),
        ],
    )
    def test_reading_a_table_is_a_mention(self, tmp_path, header, use) -> None:
        files = {
            **LIB,
            "table.py": 'from lib import save\n\nHANDLERS = {"a": save}\n',
            "app.py": f"{header}\n\n\ndef go(key):\n    {use}\n",
        }
        found = answer(build(tmp_path, files), "lib.save")
        assert found.status == "affected"
        assert found.module_level == ["table.py"]
        assert found.may_be_incomplete
        assert found.mentions["at"] == ["app.py:5"]

    def test_on_an_object(self, tmp_path) -> None:
        code = (
            "from lib import load, save\n\n\nclass Bus:\n    first = [load]\n\n"
            "    def fill(self):\n        self.handlers = {'a': save}\n\n"
            "    def send(self, key):\n        self.handlers[key]()\n"
            "        self.first[0]()\n"
        )
        graph = build(tmp_path, {**LIB, "app.py": code})
        assert answer(graph, "lib.save").mentions["at"] == ["app.py:11"]
        assert answer(graph, "lib.load").mentions["at"] == ["app.py:12"]

    def test_a_variable_of_the_same_name_is_not_the_table(self, tmp_path) -> None:
        code = "from lib import save\n\nTABLE = [save]\n\n\ndef go(TABLE):\n"
        code += "    return TABLE\n"
        graph = build(tmp_path, {**LIB, "app.py": code})
        assert answer(graph, "lib.save").mentions["total"] == 0


class TestLambda:
    def test_a_named_lambda_is_a_function(self, tmp_path) -> None:
        code = "from lib import save\n\ndouble = lambda x, y=save: save(x)\n\n\n"
        code += "def go(rows):\n    double(1)\n    return map(double, rows)\n"
        graph = build(tmp_path, {**LIB, "app.py": code})
        node = graph.nodes["app.double"]
        assert node.node_type is NodeType.FUNCTION
        assert (node.name, node.params, node.line_start) == ("double", ["x", "y"], 3)
        assert users(graph, "app.double") == {"app.go"}
        assert users(graph, "lib.save") == {"app.double"}

    @pytest.mark.parametrize(
        "code",
        [
            "f = 1\nf = lambda: save()",
            "f = lambda: save()\nf = lambda: save()",
            "if x:\n    f = lambda: save()",
            "f = g = lambda: save()",
            "f = [lambda: save()]",
        ],
    )
    def test_only_when_the_name_means_nothing_else(self, tmp_path, code) -> None:
        text = f"from lib import save\n\n{code}\n"
        graph = build(tmp_path, {**LIB, "app.py": text})
        assert set(graph.nodes) == {"lib.save", "lib.load"}
        assert users(graph, "lib.save") == {"app.py"}


class TestInTheGraph:
    CODE = "from lib import save\n\n\ndef go():\n    save()\n    run(save)\n"

    def test_called_and_handed_on_is_one_edge(self, tmp_path) -> None:
        code = self.CODE + "\n\nclass Row:\n    pass\n\n\ndef make():\n"
        code += "    run(Row)\n    return Row()\n"
        graph = build(tmp_path, {**LIB, "app.py": code})
        result = QueryEngine(graph).query_node("lib.save")
        assert result is not None
        assert result.dependents.count("app.go") == 1
        kinds = [e.edge_type for e in graph.edges if e.target == "app.Row"]
        assert kinds == [EdgeType.INSTANTIATES]

    def test_nothing_of_the_search_is_left_in_the_graph(self, tmp_path) -> None:
        graph = build(tmp_path, {**LIB, "app.py": self.CODE})
        assert all(e.target and e.metadata.get("via") != "names" for e in graph.edges)
        assert not [e for e in graph.edges if {"at", "exact"} & set(e.metadata)]

    def test_the_cache_gives_the_same_graph(self, tmp_path) -> None:
        files = {
            **LIB,
            "app.py": self.CODE + "\nT = {'a': save}\nf = lambda: save()\n",
            "more.py": "from app import T\nfrom lib import load\n\nget = cache(load)\n"
            "\n\ndef go():\n    get()\n    return T\n",
        }
        plain = build(tmp_path, files)
        for _ in range(3):  # written, read, read after it was written again
            cached = build(tmp_path, files, use_cache=True)
            assert [e.to_dict() for e in cached.edges] == [
                e.to_dict() for e in plain.edges
            ]
            assert cached.metadata["mentions"] == plain.metadata["mentions"]
            assert cached.metadata["files"] == plain.metadata["files"]

    def test_ids_shortened_by_base_module(self, tmp_path) -> None:
        files = {
            "backend/app/__init__.py": "",
            "backend/app/db.py": "def get_db():\n    pass\n",
            "backend/app/main.py": "from app.db import get_db\n\n\n"
            "def read(db=Depends(get_db)):\n    pass\n",
        }
        source = SourceConfig(path="backend", language="python", base_module="app")
        config = Config(
            project="x", sources=[source], project_root=write(tmp_path, files)
        )
        graph = GraphBuilder(config, use_cache=False).build()
        assert users(graph, "app.db.get_db") == {"app.main.read"}

    def test_src_layout_from_a_test(self, tmp_path) -> None:
        files = {
            "src/shop/__init__.py": "",
            "src/shop/db.py": "def get_db():\n    pass\n",
            "tests/test_db.py": "from shop.db import get_db\n\n\n"
            "def test_it():\n    run(get_db)\n",
        }
        graph = build(tmp_path, files)
        assert users(graph, "src.shop.db.get_db") == {"tests.test_db.test_it"}

    def test_a_feature_depends_on_what_it_hands_on(self, tmp_path) -> None:
        code = "from lib import save\n\n\ndef go():\n    run(save)\n"
        store = FeatureStore()
        store.upsert_feature("app", "App", ["app.py"])
        scope = FeatureMap(store, build(tmp_path, {**LIB, "app.py": code})).scope("app")
        assert scope.reached_nodes == ["lib.save"]

    def test_the_method_of_a_child_may_be_the_one_handed_on(self, tmp_path) -> None:
        code = (
            "class Base:\n    def go(self):\n        run(self.save)\n\n"
            "    def save(self):\n        pass\n\n\n"
            "class Child(Base):\n    def save(self):\n        pass\n"
        )
        graph = build(tmp_path, {"app.py": code})
        assert answer(graph, "app.Base.save").affected == ["app.Base.go"]
        child = answer(graph, "app.Child.save")
        assert (child.status, child.through_family) == ("unknown", ["app.Base.go"])

    def test_a_change_reaches_the_code_that_hands_it_on(self, tmp_path) -> None:
        code = "from lib import save\n\n\ndef go():\n    run(save)\n"
        before = build(tmp_path, {**LIB, "app.py": code})
        changed = LIB["lib.py"].replace("save(*args)", "save(first)")
        after = build(tmp_path, {"lib.py": changed})
        diff = SnapshotDiff(before, after).compute()
        assert [c.name for c in diff.affected_callers] == ["go"]
        assert diff.edges_added == [] and diff.edges_removed == []


def places(graph: Graph, target: str) -> list[str]:
    """Where ``impact`` warns that there may be more users of ``target``."""
    found = answer(graph, target)
    assert found.status != "none_found"
    assert found.may_be_incomplete == bool(found.mentions["at"])
    return found.mentions["at"]


TABLE = "from lib import save\n\nTOOLS = {'a': save}\n"
GO = "\n\ndef go(key):\n    TOOLS[key]()\n"
DEPS = "from lib import save\n\nDb = Annotated[int, Depends(save)]\n"


# HC-AI | ticket: FDD-TOOL-CODEMAP
class TestReadersOfATable:
    """Every place that may read what holds a function is named, or nothing is
    said to be complete. A name is another one only when the scopes say so."""

    @pytest.mark.parametrize(
        "code, line",
        [
            ("def read(db: Db):\n    pass\n", 3),
            ("async def read(db: Db, n: int = 1) -> int:\n    pass\n", 3),
            ("def read(n: int,\n         db: Db):\n    pass\n", 4),
            ("def read(*, Dbx=1, db: Db = None):\n    pass\n", 3),
            ("def read(db: 'Db'):\n    pass\n", 3),
            ("def read(db: 'list[Db]') -> int:\n    pass\n", 3),
            ("def read() -> Db:\n    pass\n", 3),
            ("class Args:\n    db: Db\n", 4),
            ("def read(db=Db):\n    pass\n", 3),
            ("def read(db=run(Db)):\n    pass\n", 3),
            ("@router.get('/', deps=[Db])\ndef read():\n    pass\n", 3),
            ("class Agent:\n    db = Db\n", 4),
            ("class Agent:\n    def f(self):\n        pass\n\n    db = Db\n", 7),
            ('class Agent:\n    """(Db): x"""\n\n    db = Db\n', 6),
            ("class Agent:\n    # as Db\n\n    def f(self):\n        Db()\n", 7),
            ("def f():\n    # for Db in x\n    return Db\n", 5),
            ("def f():\n    Agent(\n        Db=Db,\n    )\n", 5),
            ("def f():\n    Agent(Db=Db)\n", 4),
            ("def f():\n    print('for Db in x', Db)\n", 4),
            ("def f():\n    return f'{Db}'\n", 4),
            ("def f():\n    return [x for x in Db]\n", 4),
            ("def f():\n    def g(Db):\n        pass\n\n    return Db\n", 7),
            ("def f():\n    [Db for Db in x]\n    return Db\n", 5),
            ("def f():\n    global Db\n    Db()\n    Db = 1\n", 5),
        ],
    )
    def test_a_use_that_only_looks_like_another_name(
        self, tmp_path, code, line
    ) -> None:
        reader = f"from app import Db\n\n{code}"
        graph = build(tmp_path, {**LIB, "app.py": DEPS, "r.py": reader})
        assert users(graph, "lib.save") == {"app.py"}
        assert f"r.py:{line}" in places(graph, "lib.save")

    @pytest.mark.parametrize(
        "code",
        [
            "from app import Db\n\n\ndef f(Db):\n    return Db\n",
            "from app import Db\n\n\ndef f(*Db):\n    return Db\n",
            "from app import Db\n\n\ndef f():\n    Db = 1\n    return Db\n",
            "from app import Db\n\n\ndef f(x):\n    for Db in x:\n        run(Db)\n",
            "from app import Db\n\n\ndef f(x):\n    with x as Db:\n        run(Db)\n",
            "from app import Db\n\n\ndef f(x):\n    return [Db for Db in x]\n",
            "from app import Db\n\nf = lambda Db: Db\n",
            "from app import Db\n\n\ndef f():\n    from other import Db\n\n    Db()\n",
            "from app import Db\n\n\ndef f(Db):\n    def g():\n        Db()\n",
            "from other import Db\n\n\ndef f():\n    return Db\n",
            "from sqlalchemy import Db\n\n\ndef f():\n    return Db\n",
            "Db = 1\n\n\ndef f():\n    return Db\n",
            "import other\n\n\ndef f():\n    return other.Db\n",
            "import flask\n\n\ndef f():\n    return flask.Db\n",
            'from app import Db\n\n\ndef f():\n    """Uses Db."""  # Db\n',
            "from app import Db\n\n\ndef f():\n    run(Db=1)\n",
        ],
    )
    def test_another_variable_of_that_name(self, tmp_path, code) -> None:
        files = {**LIB, "app.py": DEPS, "other.py": "Db = 1\n", "r.py": code}
        assert places(build(tmp_path, files), "lib.save") == []

    @pytest.mark.parametrize(
        "files",
        [
            {"r.py": "from app import *\n\nx = TOOLS\n"},
            {"a.py": "from app import *\n", "r.py": "from a import *\n\nx = TOOLS\n"},
            {"r.py": "import app\n\nx = app.TOOLS\n"},
            {"r.py": "import app as a\n\nx = a.TOOLS\n"},
            {"r.py": "def f():\n    import app\n    return app.TOOLS\n"},
            {"r.py": "def f():\n    from app import TOOLS\n    return TOOLS\n"},
            {
                "r.py": "try:\n    from app import TOOLS\nexcept E:\n    TOOLS = 1\n"
                "f(TOOLS)\n"
            },
            {"r.py": "from app import TOOLS as T\n\nx = T\n"},
            {
                "p/__init__.py": "from .q import B as C\n",
                "p/q/__init__.py": "from app import TOOLS as B\n",
                "r.py": "from p import C as D\n\nx = D\n",
            },
            {
                "p/__init__.py": "from app import TOOLS\n",
                "r.py": "import p\n\nx = p.TOOLS\n",
            },
            {
                "p/__init__.py": "from app import *\n",
                "r.py": "from p import TOOLS\n\nx = TOOLS\n",
            },
            {"r.py": "from backend.app import TOOLS\n\nx = TOOLS\n"},
        ],
    )
    def test_through_the_imports(self, tmp_path, files) -> None:
        graph = build(tmp_path, {**LIB, "app.py": TABLE, **files})
        assert users(graph, "lib.save") == {"app.py"}
        assert any(place.startswith("r.py:") for place in places(graph, "lib.save"))

    @pytest.mark.parametrize(
        "code",
        [
            "import pkg.table\n\n\ndef go(key):\n    pkg.table.TOOLS[key]()\n",
            "import pkg.table as t\n\n\ndef go(key):\n    t.TOOLS[key]()\n",
            "from pkg import table\n\n\ndef go(key):\n    table.TOOLS[key]()\n",
            "from pkg import table as t\n\n\ndef go(key):\n    t.TOOLS[key]()\n",
        ],
    )
    def test_through_a_module_of_a_package(self, tmp_path, code) -> None:
        files = {**LIB, "pkg/__init__.py": "", "pkg/table.py": TABLE, "r.py": code}
        assert places(build(tmp_path, files), "lib.save") == ["r.py:5"]

    def test_star_import_without_the_table(self, tmp_path) -> None:
        files = {
            **LIB,
            "app.py": "from lib import save\n\n__all__ = ['x']\nTOOLS = [save]\n",
            "other.py": "TOOLS = [1]\n",
            "r.py": f"from other import *\nfrom app import *{GO}",
        }
        assert places(build(tmp_path, files), "lib.save") == []

    def test_an_enum_is_read_by_a_loop(self, tmp_path) -> None:
        code = "from lib import save\n\n\nclass Kind(Enum):\n    A = partial(save)\n"
        graph = build(tmp_path, {**LIB, "app.py": code})
        assert places(graph, "lib.save") == ["app.py:5"]

    def test_a_file_outside_the_sources(self, tmp_path) -> None:
        files = {
            "src/lib.py": LIB["lib.py"],
            "src/app.py": TABLE,
            "run.py": "from src.app import TOOLS as T\n\n\ndef go():\n    T['a']()\n",
        }
        source = SourceConfig(path="src", language="python", base_module="src")
        config = Config(
            project="x", sources=[source], project_root=write(tmp_path, files)
        )
        graph = GraphBuilder(config, use_cache=False).build()
        assert "run.py:5" in places(graph, "src.lib.save")

    @pytest.mark.parametrize(
        "use", ["getattr(app, 'TOOLS')", "load('app.TOOLS')", "load('app:TOOLS')"]
    )
    def test_a_table_named_in_a_string(self, tmp_path, use) -> None:
        reader = f"import app\n\n\ndef go():\n    {use}['a']()\n"
        graph = build(tmp_path, {**LIB, "app.py": TABLE, "r.py": reader})
        assert places(graph, "lib.save") == ["r.py:5"]

    def test_a_reader_that_does_not_parse(self, tmp_path) -> None:
        reader = "from app import TOOLS\n\n\ndef go(k:\n    TOOLS[k]()\n"
        graph = build(tmp_path, {**LIB, "app.py": TABLE, "r.py": reader})
        assert "r.py:5" in places(graph, "lib.save")


# HC-AI | ticket: FDD-TOOL-CODEMAP
class TestPackageOrModule:
    """`bus` in `from shop import bus`: what `__init__` says comes first."""

    FILES = {
        "shop/bus.py": "def publish():\n    pass\n",
        "shop/core.py": "class Bus:\n    def publish(self):\n        pass\n",
        "main.py": "from shop import bus\n\n\ndef go():\n    run(bus.publish)\n",
    }

    @pytest.mark.parametrize(
        "init",
        [
            "from .core import Bus\n\nbus = Bus()\n",
            "from .core import the_bus as bus\n",
            "from .core import *\n\nbus: object = make()\n",
            "if X:\n    bus = None\n",
            "def __getattr__(name):\n    if name == 'bus':\n        return Bus()\n",
        ],
    )
    def test_a_name_that_the_package_gives_a_value(self, tmp_path, init) -> None:
        graph = build(tmp_path, {**self.FILES, "shop/__init__.py": init})
        assert "main.go" not in users(graph, "shop.bus.publish")
        assert "main.py:5" in places(graph, "shop.bus.publish")

    def test_a_class_of_the_package(self, tmp_path) -> None:
        init = "from .core import Bus as bus\n"
        graph = build(tmp_path, {**self.FILES, "shop/__init__.py": init})
        assert users(graph, "shop.core.Bus.publish") == {"main.go"}
        assert users(graph, "shop.bus.publish") == set()

    @pytest.mark.parametrize(
        "init, use",
        [
            ("", "from shop import bus\n\n\ndef go():\n    run(bus.publish)\n"),
            ("from . import bus\n", FILES["main.py"]),
            ("from .core import Bus\n", FILES["main.py"]),
            (
                "bus = 1\n",
                "from shop.bus import publish\n\n\ndef go():\n    run(publish)\n",
            ),
        ],
    )
    def test_the_module(self, tmp_path, init, use) -> None:
        files = {**self.FILES, "shop/__init__.py": init, "main.py": use}
        graph = build(tmp_path, files)
        assert users(graph, "shop.bus.publish") == {"main.go"}


# HC-AI | ticket: FDD-TOOL-CODEMAP
class TestAttributes:
    USE = "\n\ndef fire(bot, key):\n    bot.%s\n"

    @pytest.mark.parametrize(
        "code, use",
        [
            ("class Bot:\n    handler = staticmethod(save)\n", "handler()"),
            ("class Bot:\n    handler = property(save)\n", "handler"),
            ("class Bot:\n    handler: object = field(default=save)\n", "handler()"),
            ("class Bot:\n    table = {'a': save}\n", "table[key]()"),
            ("class Bot:\n    table = []\n    table.append(save)\n", "table[0]()"),
            ("def s(b):\n    b.handler = save\n", "handler()"),
            ("def s(app):\n    app.state.notify = save\n", "state.notify()"),
            ("def s(reg):\n    reg.hooks = [save]\n", "hooks[0]()"),
            ("def s(reg):\n    reg.hooks['x'] = save\n", "hooks['x']()"),
            ("def s(reg):\n    reg.a, reg.hooks = 1, save\n", "hooks()"),
            ("class Bot:\n    def s(self):\n        self.h = cache(save)\n", "h()"),
            ("def s(b):\n    b.hooks.on['x'].append(save)\n", "on['x'][0]()"),
        ],
    )
    def test_read_in_another_file(self, tmp_path, code, use) -> None:
        app = f"from lib import save\n\n\n{code}"
        reader = f"import os\n{self.USE % use}"
        graph = build(tmp_path, {**LIB, "app.py": app, "r.py": reader})
        assert "r.py:5" in places(graph, "lib.save")

    def test_a_child_gives_what_its_parent_reads(self, tmp_path) -> None:
        base = "class Base:\n    def fire(self):\n        self.table['a']()\n"
        child = (
            "from base import Base\nfrom lib import save\n\n\n"
            "class Child(Base):\n    table = {'a': save}\n"
        )
        graph = build(tmp_path, {**LIB, "base.py": base, "child.py": child})
        assert places(graph, "lib.save") == ["base.py:3"]

    @pytest.mark.parametrize(
        "use", ["getattr(bot, 'handler')()", "vars(bot)['handler']()"]
    )
    def test_read_by_a_name_in_a_string(self, tmp_path, use) -> None:
        app = "from lib import save\n\n\ndef s(b):\n    b.handler = save\n"
        reader = f"def fire(bot):\n    {use}\n"
        graph = build(tmp_path, {**LIB, "app.py": app, "r.py": reader})
        assert places(graph, "lib.save") == ["r.py:2"]

    @pytest.mark.parametrize(
        "use",
        [
            "def f(handler):\n    handler()\n",
            "def f(bot):\n    bot.handler = 1\n",
            "def f(bot):\n    bot.handlers()\n",
            "import flask\n\n\ndef f():\n    flask.handler()\n",
            "def f():\n    print('.handler')\n",
        ],
    )
    def test_not_that_attribute(self, tmp_path, use) -> None:
        app = "from lib import save\n\n\ndef s(b):\n    b.handler = save\n"
        graph = build(tmp_path, {**LIB, "app.py": app, "r.py": use})
        assert places(graph, "lib.save") == []


# HC-AI | ticket: FDD-TOOL-CODEMAP
class TestAddedByAMethod:
    @pytest.mark.parametrize(
        "code",
        [
            "HOOKS['a'] = save",
            "HOOKS.append(save)",
            "HOOKS.appendleft(save)",
            "HOOKS.add(save)",
            "HOOKS.insert(0, save)",
            "HOOKS.extend([save])",
            "HOOKS.extend((1, save))",
            "HOOKS.update(a=save)",
            "HOOKS.update({'a': save})",
            "HOOKS.setdefault('x', []).append(save)",
            "HOOKS['x'].append(save)",
            "HOOKS.set(save)",
            "HOOKS.append((1, save))",
            "HOOKS |= {'a': save}",
            "HOOKS += [save]",
        ],
    )
    @pytest.mark.parametrize("inside", [False, True])
    def test_answers_like_an_assignment(self, tmp_path, code, inside) -> None:
        app = "from lib import save\n\nHOOKS = make()\n"
        if inside:
            app += f"\n\ndef put():\n    global HOOKS\n    {code}\n"
        else:
            app += f"{code}\n"
        reader = "from app import HOOKS\n\n\ndef fire():\n    HOOKS[0]()\n"
        graph = build(tmp_path, {**LIB, "app.py": app, "r.py": reader})
        assert users(graph, "lib.save") == {"app.put" if inside else "app.py"}
        assert places(graph, "lib.save") == ["r.py:5"]

    @pytest.mark.parametrize(
        "code",
        [
            "self.hooks['a'] = save",
            "self.hooks.append(save)",
            "self.hooks.setdefault('x', []).append(save)",
            "self.hooks['x'].add(save)",
            "self.hooks.update(a=save)",
        ],
    )
    def test_on_an_object(self, tmp_path, code) -> None:
        app = (
            "from lib import save\n\n\nclass Bus:\n"
            f"    def put(self):\n        {code}\n\n"
            "    def fire(self):\n        for hook in self.hooks:\n"
            "            hook()\n"
        )
        graph = build(tmp_path, {**LIB, "app.py": app})
        assert users(graph, "lib.save") == {"app.Bus.put"}
        assert places(graph, "lib.save") == ["app.py:9"]

    @pytest.mark.parametrize(
        "code",
        [
            "from reg import HOOKS\n\nHOOKS.append(save)\n",
            "import reg\n\nreg.HOOKS.append(save)\n",
            "import reg\n\n\ndef put():\n    reg.HOOKS['a'] = save\n",
            "import backend.reg\n\nbackend.reg.HOOKS.append(save)\n",
            "from backend.reg import HOOKS\n\nHOOKS.append(save)\n",
        ],
    )
    def test_to_a_table_of_another_file(self, tmp_path, code) -> None:
        reg = "HOOKS = []\n\n\ndef fire():\n    for hook in HOOKS:\n        hook()\n"
        app = f"from lib import save\n{code}"
        graph = build(tmp_path, {**LIB, "reg.py": reg, "app.py": app})
        assert places(graph, "lib.save") == ["reg.py:5"]

    def test_only_added_to(self, tmp_path) -> None:
        app = "from lib import save\n\nHOOKS = []\nHOOKS.append(save)\n"
        more = "from app import HOOKS\n\nHOOKS.append(1)\nHOOKS['a'] = 1\n"
        more += "HOOKS['a'].append(1)\nHOOKS['a']['b'] = 1\n"
        graph = build(tmp_path, {**LIB, "app.py": app, "r.py": more})
        assert places(graph, "lib.save") == []


# HC-AI | ticket: FDD-TOOL-CODEMAP
class TestNotFollowed:
    """The function goes on from here to a place that is not looked for. There is
    an edge, and the place says that there may be more."""

    @pytest.mark.parametrize(
        "code",
        [
            "def go(self):\n    hooks = {'a': save}\n    self.hooks = hooks\n",
            "def go():\n    hooks = [1,\n             save]\n    return hooks\n",
            "def go():\n    global H\n    h = save\n    H = h\n",
            "def go():\n    hooks = []\n    hooks.append(save)\n    return hooks\n",
            "def go(hooks):\n    hooks.append(save)\n",
            "def go():\n    get_hooks()['a'] = save\n",
            "def go(cb=save):\n    return cb\n",
            "def go(*, cb=[save]):\n    return cb\n",
            "def go():\n    return save\n",
            "def go():\n    yield from [save]\n",
            "def go(obj, name):\n    setattr(obj, name, save)\n",
            "def go():\n    return type('T', (), {'cb': save})\n",
            "def go():\n    type('T', (), {'cb': save})\n",
            "def go(add):\n    add(save)\n",
            "def go(makers):\n    makers['a'](save)\n",
            "def go():\n    put(save)\n",
            "def go(bus):\n    bus.put(save)\n",
            "def go():\n    Box(save)\n",
            "def go():\n    register('a')(save)\n",
            "def go():\n    class T:\n        cb = save\n\n    return T\n",
            "def go():\n    with ctx(save) as x:\n        return x\n",
            "def go():\n    return [f for f in (save, 1)]\n",
            "def go():\n    if (h := save):\n        run(h)\n",
            "def go():\n    globals()['H'] = save\n",
            "def go():\n    sys.modules['x'].H = save\n",
        ],
    )
    def test_the_place_keeps_its_warning(self, tmp_path, code) -> None:
        app = (
            "from lib import save\nfrom other import Box, put, register\n"
            f"from x import ctx, get_hooks\n\n\n{code}"
        )
        other = (
            "class Box:\n    def __init__(self, cb):\n        self.cb = cb\n\n\n"
            "def put(cb):\n    ALL.append(cb)\n\n\n"
            "def register(name):\n    return put\n"
        )
        graph = build(tmp_path, {**LIB, "app.py": app, "other.py": other})
        at = 1 + next(i for i, s in enumerate(app.split("\n")) if "save" in s and i)
        assert users(graph, "lib.save") == {"app.go"}
        assert f"app.py:{at}" in places(graph, "lib.save")

    @pytest.mark.parametrize(
        "code",
        [
            "def go(db=Depends(save)):\n    return db\n",
            "def go(db: Annotated[int, Depends(save)]):\n    return db\n",
            "def go(rows):\n    return sorted(rows, key=save)[0]\n",
            "def go(rows):\n    same = isinstance(rows, save)\n    return same\n",
            "def go():\n    run(save)\n",
        ],
    )
    def test_the_function_does_not_go_on(self, tmp_path, code) -> None:
        app = f"from lib import save\nfrom x import Annotated, Depends, run\n\n\n{code}"
        graph = build(tmp_path, {**LIB, "app.py": app})
        assert users(graph, "lib.save") == {"app.go"}
        assert places(graph, "lib.save") == []


# HC-AI | ticket: FDD-TOOL-CODEMAP
class TestLimits:
    def test_two_files_with_one_module_id_get_no_edge(self, tmp_path) -> None:
        # Both are `app.db`. `get_db` is only in the one that `main` cannot mean.
        files = {
            "one/app/db.py": "def get_db():\n    pass\n",
            "two/app/db.py": "from other import get_db\n",
            "two/app/main.py": "from .db import get_db\n\n\n"
            "def go():\n    run(get_db)\n",
        }
        config = Config(
            project="x",
            sources=[
                SourceConfig(path=path, language="python", base_module="app")
                for path in ("one", "two")
            ],
            project_root=write(tmp_path, files),
        )
        graph = GraphBuilder(config, use_cache=False).build()
        assert users(graph, "app.db.get_db") == set()
        assert places(graph, "app.db.get_db") == ["two/app/main.py:5"]

    def test_a_line_with_letters_of_more_than_one_byte(self, tmp_path) -> None:
        # Python counts columns in bytes. `form.save()` is not known, so only the
        # exact column tells that line 6 is the place of the edge.
        code = (
            "from lib import save\n\n\ndef go(form):\n    form.save()\n"
            "    run('đường dẫn', save)\n"
        )
        graph = build(tmp_path, {**LIB, "app.py": code})
        assert users(graph, "lib.save") == {"app.go"}
        assert places(graph, "lib.save") == ["app.py:5"]

    @pytest.mark.parametrize(
        "method, line",
        [
            ("    def __enter__(self):\n        run(save)\n", 6),
            ("    @load(save)\n    def __enter__(self):\n        pass\n", 5),
        ],
    )
    def test_code_without_a_node_has_no_edge(self, tmp_path, method, line) -> None:
        code = f"from lib import load, save\n\n\nclass Bot:\n{method}"
        graph = build(tmp_path, {**LIB, "app.py": code})
        assert users(graph, "lib.save") == set()
        assert places(graph, "lib.save") == [f"app.py:{line}"]

    @pytest.mark.parametrize("levels, linked", [(4, True), (9, False)])
    def test_a_long_chain_of_imports(self, tmp_path, levels, linked) -> None:
        files = {**LIB, "m0.py": "from lib import save\n"}
        for i in range(1, levels):
            files[f"m{i}.py"] = f"from m{i - 1} import save\n"
        files["app.py"] = (
            f"from m{levels - 1} import save\n\n\ndef go():\n    run(save)\n"
        )
        graph = build(tmp_path, files)
        assert users(graph, "lib.save") == ({"app.go"} if linked else set())
        assert ("app.py:5" in places(graph, "lib.save")) is not linked

    def test_a_large_class_that_reads_one_table(self, tmp_path) -> None:
        # The work has to grow with the size of the file, not with its square
        def count(methods: int) -> int:
            code = (
                TABLE
                + "\n\nclass Big:\n"
                + "\n".join(
                    f"    def m{i}(self, key):\n        return TOOLS[key]({i})\n"
                    for i in range(methods)
                )
            )
            root = tmp_path / str(methods)
            root.mkdir()
            write(root, {**LIB, "app.py": code})
            builder = GraphBuilder(Config.auto_detect(root), use_cache=False)
            calls = 0

            def step(_frame, _event, _arg) -> None:
                nonlocal calls
                calls += 1

            sys.setprofile(step)
            try:
                graph = builder.build()
            finally:
                sys.setprofile(None)
            assert answer(graph, "lib.save").mentions["total"] == methods
            return calls

        assert count(400) < 5 * count(100)
