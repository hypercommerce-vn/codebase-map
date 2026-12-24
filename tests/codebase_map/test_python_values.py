# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-103: a Python function that is handed on instead of called.

`Depends(get_db)`, `{"a": on_a}` and `load = cache(_load)` name a function without
calling it. Each case says which edges CBM has to find, or that there is none: a
link to the wrong function is worse than "unknown".

CBM does not look for what gets the function from there, so ``impact`` names the
place with a warning. ``TestUsedOnTheSpot`` has the few exceptions. Whoever adds one
there has to be sure that the function cannot be stored or passed on.
"""

from __future__ import annotations

import ast
import builtins
import keyword
import sys
import time
from pathlib import Path

import pytest

from codebase_map.config import Config, SourceConfig
from codebase_map.features import FeatureMap, FeatureStore
from codebase_map.graph import mentions
from codebase_map.graph.builder import GraphBuilder
from codebase_map.graph.impact import NodeImpact
from codebase_map.graph.models import EdgeType, Graph, NodeType
from codebase_map.graph.query import QueryEngine
from codebase_map.graph.snapshot_diff import SnapshotDiff
from codebase_map.parsers import python_values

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


def places(graph: Graph, target: str) -> list[str]:
    """Where ``impact`` warns that there may be more users of ``target``."""
    found = answer(graph, target)
    assert found.status != "none_found"
    assert found.may_be_incomplete or not found.mentions["at"]
    return found.mentions["at"]


class TestHandedOn:
    @pytest.mark.parametrize(
        "code",
        [
            "Button(command=save)",
            "executor.submit(save, 1)",
            "partial(save, 1)",
            "run(*[save], **{'key': save})",
            "tools = [save]",
            "tools = (1, save)",
            "tools = {save}",
            'tools = {"a": save}',
            'tools = {"a": {"b": [save]}}',
            "handler = save",
            "handler: object = save",
            "handler = save if rows else None",
            "handler = given or save",
            "obj.handler = save",
            'rows["a"] = save',
            "return save",
            "return [save, 1]",
            "yield save",
            "run(lambda: save)",
            "for item in (save, 1):\n        item()",
        ],
    )
    def test_every_way_to_hand_a_function_on(self, tmp_path, code) -> None:
        text = f"from lib import save\n\n\ndef go(rows):\n    {code}\n"
        graph = build(tmp_path, {**LIB, "app.py": text})
        assert users(graph, "lib.save") == {"app.go"}
        edge = next(
            e
            for e in graph.edges
            if e.target == "lib.save" and e.edge_type is EdgeType.CALLS
        )
        assert edge.metadata == {"via": "value"}
        assert places(graph, "lib.save") == ["app.py:5"]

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
            (
                {
                    "app/json.py": "def dumps():\n    pass\n",
                    "app/api.py": "from json import dumps\n",
                    "app/main.py": "from api import dumps\n\nrun(dumps)\n",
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
        assert form.mentions["at"] == ["app.py:5", "app.py:6"]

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
        assert places(graph, "app.auth") == ["app.py:5"]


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

    @pytest.mark.parametrize(
        "core, linked",
        [("__all__ = ['x']\nbus = 1\n", True), ("bus = 1\n", False)],
    )
    def test_a_star_import_of_the_package(self, tmp_path, core, linked) -> None:
        files = {"shop/__init__.py": "from .core import *\n", "shop/core.py": core}
        graph = build(tmp_path, {**self.FILES, **files})
        assert ("main.go" in users(graph, "shop.bus.publish")) is linked
        assert "main.py:5" in places(graph, "shop.bus.publish")

    def test_files_that_import_everything_of_each_other(self, tmp_path) -> None:
        names = [f"m{i}" for i in range(40)]
        stars = {name: f"from .{name} import *\n" for name in names}
        files = {
            f"p/{name}.py": "".join(stars[x] for x in names if x != name)
            for name in names
        }
        files["p/m0.py"] += "\n\ndef save():\n    pass\n"
        files["p/__init__.py"] = "".join(stars.values())
        files["app.py"] = "from p import m0\n\nTOOLS = [m0.save]\n"
        start = time.monotonic()
        assert users(build(tmp_path, files), "p.m0.save") == {"app.py"}
        assert time.monotonic() - start < 20  # without a limit it does not end

    def test_the_folder_of_the_importer_comes_first(self, tmp_path) -> None:
        files = {
            "one/db.py": "def get_db():\n    pass\n",
            "two/db.py": "def get_db():\n    pass\n",
            "two/app.py": "from db import get_db\n\nTOOLS = [get_db]\n",
        }
        graph = build(tmp_path, files)
        assert users(graph, "two.db.get_db") == {"two/app.py"}
        assert users(graph, "one.db.get_db") == set()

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
            "import atexit\nfrom lib import save\n\ndef go(form):\n    form.save()\n"
            "    atexit.register('đường dẫn', save)\n"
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

    def test_a_long_table_is_walked_once(self, tmp_path, monkeypatch) -> None:
        calls = []
        wrapped = python_values._wrapped

        def count(value):
            calls.append(value)
            return wrapped(value)

        monkeypatch.setattr(python_values, "_wrapped", count)
        rows = ", ".join(f"path('{i}', save)" for i in range(50))
        code = f"from lib import save\n\nurls = urlpatterns({rows})\n"
        assert users(build(tmp_path, {**LIB, "app.py": code}), "lib.save")
        assert len(calls) < 500  # 50 items, each with its parts, a few times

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
        assert places(graph, "lib.save") == ["app.py:5"]


# HC-AI | ticket: FDD-TOOL-CODEMAP
HEAD = (
    "import atexit\nimport builtins, heapq\nimport streamlit as st\n"
    "from fastapi import Depends, Security\nfrom ext import Tool, bus, order_paid\n"
    "from lib import load, save\nfrom ours import REPO, ALL, Signal, add\n\n\n"
)
OURS = {
    "ours.py": "ALL = []\n\n\ndef add(fn):\n    ALL.append(fn)\n\n\n"
    "class Repo:\n    def add(self, fn):\n        self.fn = fn\n\n\n"
    "class Signal:\n    def connect(self, fn):\n        self.fn = fn\n\n\n"
    "REPO = Repo()\n"
}


def warned(root: Path, code: str, head: str = HEAD) -> list[int]:
    """Lines of ``code`` that keep a warning, once there is an edge to `save`."""
    graph = build(root, {**LIB, **OURS, "app.py": head + code})
    assert users(graph, "lib.save")
    first = head.count("\n")
    found = [place.rpartition(":") for place in places(graph, "lib.save")]
    assert {path for path, _, _ in found} <= {"app.py"}
    return [int(line) - first for _, _, line in found]


class TestUsedOnTheSpot:
    """The closed list: only here has the edge said everything."""

    @pytest.mark.parametrize(
        "code",
        [
            # A dependency in a parameter or a decorator
            "def go(db=Depends(save)):\n    return db\n",
            "def go(db: int = Security(save, scopes=['a'])):\n    return db\n",
            "def go(*, db=Depends(dependency=save)):\n    return db\n",
            "def go(db: Annotated[int, Depends(save)]):\n    return db\n",
            "@app.get('/', dependencies=[Depends(save)])\ndef go():\n    pass\n",
            # Functions that only look
            "def go(rows):\n    return sorted(rows, key=save)\n",
            "def go(rows):\n    return max(rows, key=save), min(rows, key=save)\n",
            "def go(rows):\n    rows.sort(key=save)\n",
            "def go(row):\n    ok = isinstance(row, save)\n    return ok\n",
            "def go(row):\n    return isinstance(row, (int, save))\n",
            "def go():\n    return callable(save) and hasattr(save, 'x')\n",
            "def go(row):\n    return row in (save, load)\n",
            "def go():\n    try:\n        1\n    except (OSError, save):\n        1\n",
            # Another package gets it, and nobody gets the result
            "def go():\n    st.button('x', on_click=save)\n",
            "def go():\n    if st.button('x', on_click=save):\n        pass\n",
            "def go(x):\n    if x and not st.button('x', on_click=save):\n        1\n",
            "def go():\n    Tool(save)\n",
            "async def go():\n    await order_paid(save)\n",
            "atexit.register(save)\n",
            "print(save)\n",
            # What a lambda calls goes where the lambda goes
            "def go(rows):\n    return sorted(rows, key=lambda row: save(row))\n",
            "def go():\n    st.button('x', on_click=lambda: save())\n",
            # Inside a lambda that is itself used on the spot
            "def go(x):\n    x.sort(key=lambda r: isinstance(r, save))\n",
            "def go(x):\n    return max(x, key=lambda r: min(r, key=save))\n",
            "def go(x):\n    st.button('x', on_click=lambda: print(save))\n",
        ],
    )
    def test_no_warning(self, tmp_path, code) -> None:
        assert warned(tmp_path, code) == []

    @pytest.mark.parametrize(
        "code, line",
        [
            # A dependency with a name can be used anywhere
            ("Db = Depends(save)\n", 1),
            ("Db = Annotated[int, Depends(save)]\n", 1),
            ("class Form:\n    db: int = Depends(save)\n", 2),
            ("def go(db=make(Depends(save))):\n    return db\n", 1),
            ("def go(db=[Depends(save)]):\n    return db\n", 1),
            ("def go(db: Annotated[int, x(Depends(save))]):\n    return db\n", 1),
            ("def go(db=save):\n    return db\n", 1),
            ("def go():\n    db = Depends(save)\n    return db\n", 2),
            ("@app.get('/', on=save)\ndef go():\n    pass\n", 1),
            ("@atexit.register(save)\ndef go():\n    pass\n", 1),
            ("@atexit.register(save)\nclass Form:\n    pass\n", 1),
            # The function is among what is sorted or stored
            ("def go():\n    return sorted([save, load])\n", 2),
            ("def go():\n    return max(save, load)\n", 2),
            ("def go(rows):\n    rows.add(key=save)\n", 2),
            ("def go(rows):\n    return filter(save, rows)\n", 2),
            ("def go(rows):\n    return groupby(rows, key=save)\n", 2),
            ("def go(sorted):\n    return sorted([], key=save)\n", 2),
            ("def go(callable):\n    callable(save)\n", 2),
            ("def go():\n    return callable, save\n", 2),
            ("def go(b):\n    setattr(b, 'on_a', save)\n", 2),
            ("def go(jobs):\n    heapq.heappush(jobs, save)\n", 2),
            ("def go(b):\n    object.__setattr__(b, 'on_a', save)\n", 2),
            ("def go(b):\n    builtins.setattr(b, 'on_a', save)\n", 2),
            # Someone gets the result
            ("tool = Tool(save)\n", 1),
            ("def go():\n    return Tool(save)\n", 2),
            ("def go():\n    Tool(save).start()\n", 2),
            ("def go():\n    st.write(Tool(save))\n", 2),
            ("def go():\n    if (b := Tool(save)):\n        pass\n", 2),
            ("def go():\n    with Tool(save) as tool:\n        tool()\n", 2),
            ("def go():\n    [Tool(save) for _ in 'ab']\n", 2),
            ("def go():\n    st.tabs([save])\n", 2),
            # It is not known who runs the code around it
            ("T = {'a': lambda rows: sorted(rows, key=save)}\n", 1),
            ("def go(rows):\n    return lambda: sorted(rows, key=save)\n", 2),
            ("def go(rows):\n    B(command=lambda: rows.sort(key=save))\n", 2),
            ("def go():\n    return filter(lambda x: isinstance(x, save), [])\n", 2),
            ("def go():\n    return [lambda x=Depends(save): x]\n", 2),
            ("def go(k=lambda r: sorted(r, key=save)):\n    return k\n", 1),
            ("def go():\n    run(lambda: sorted([], key=lambda x: save(x)))\n", 2),
            ("def go():\n    st.write(lambda: st.button('x', save))\n", 2),
            ("def go():\n    add(lambda x=Depends(save): x)\n", 2),
            (
                "def go(b):\n    def f(x):\n        max(x, key=save)\n\n    b(f)\n",
                3,
            ),
            (
                "def go(b):\n    def f():\n        atexit.register(save)\n\n    b(f)\n",
                3,
            ),
            (
                "def go(app):\n    @app.get('/')\n    def f(x=Depends(save)): 1\n",
                3,
            ),
            (
                "def go():\n    class T:\n        def f(self, x):\n"
                "            return x in (save, load)\n\n    return T\n",
                4,
            ),
            ("if load:\n\n    def f(x):\n        return sorted(x, key=save)\n", 4),
            # It is not sure what is called
            ("def go():\n    bus.subscribe(save)\n", 2),
            ("def go():\n    st.sidebar.button('x', on_click=save)\n", 2),
            ("def go(st):\n    st.button('x', on_click=save)\n", 2),
            ("def go():\n    unknown(save)\n", 2),
            (
                "def go(rows, r):\n    rows.sort(key=lambda x: r(lambda: save()))\n",
                2,
            ),
        ],
    )
    def test_nearly_the_same(self, tmp_path, code, line) -> None:
        assert warned(tmp_path, code) == [line]

    def lines_without_a_warning(self, root: Path, monkeypatch, lines) -> list[str]:
        monkeypatch.setattr(mentions, "MAX_PLACES", len(lines))
        head = (
            "from lib import save\nfrom fastapi import Body, Depends, Header, Query\n"
        )
        head += "from fastapi import Cookie, File, Form, Path, Security\n"
        head += "from ext import Inject, Provide, groupby, merge, nlargest, sort\n"
        head += "from ext import Provider, accumulate, bisect, insort, unique\n"
        files = {**LIB, "app.py": head + "\n".join(lines) + "\n"}
        graph = build(root, files)
        assert users(graph, "lib.save")
        found = graph.metadata["mentions"]["save"]["at"]
        return [x for i, x in enumerate(lines, 6) if f"app.py:{i}" not in found]

    def test_no_other_builtin_is_on_the_list(self, tmp_path, monkeypatch) -> None:
        names = sorted(name for name in dir(builtins) if name.isidentifier())
        names = [name for name in names if not keyword.iskeyword(name)]
        plain = [f"x = {name}(save)" for name in names]
        with_key = [f"x = {name}(y, key=save)" for name in names]
        found = self.lines_without_a_warning(tmp_path, monkeypatch, plain + with_key)
        looks = "bool callable hasattr hash id isinstance issubclass len print repr str"
        assert found == [
            *(f"x = {name}(save)" for name in looks.split()),
            *(f"x = {name}(y, key=save)" for name in ("max", "min", "sorted")),
        ]

    def test_no_other_default_is_on_the_list(self, tmp_path, monkeypatch) -> None:
        names = "Depends Security Body Cookie File Form Header Path Query".split()
        names += "Inject Provide Provider make".split()
        lines = [f"def go{i}(x={name}(save)): 1" for i, name in enumerate(names)]
        found = self.lines_without_a_warning(tmp_path, monkeypatch, lines)
        assert found == lines[:2]

    def test_no_other_function_with_a_key_is_on_the_list(
        self, tmp_path, monkeypatch
    ) -> None:
        names = "groupby merge nlargest accumulate bisect insort sort unique".split()
        lines = [f"x = {name}(y, key=save)" for name in names]
        lines += [f"x = y.{name}(key=save)" for name in names]
        found = self.lines_without_a_warning(tmp_path, monkeypatch, lines)
        assert found == ["x = y.sort(key=save)"]

    @pytest.mark.parametrize(
        "path, text",
        [
            ("shop.py", "class Shop:\n    def sort(self, key):\n        1\n"),
            ("shop.py", "if X:\n    async def sort(key):\n        1\n"),
            ("other/shop.py", "class Shop:\n    def sort(self, key):\n        1\n"),
            ("shop.py", "class Shop:\n    sort = order\n"),
            ("shop.py", "class Shop:\n    sort: Any = lambda self, key: 1\n"),
            ("shop.py", "class Shop:\n    def go(self):\n        self.sort = f\n"),
            ("shop.py", "setattr(Shop, 'sort', order)\n"),
        ],
    )
    def test_the_project_has_a_sort(self, tmp_path, path, text) -> None:
        code = "from lib import save\n\n\ndef go(rows):\n    rows.sort(key=save)\n"
        files = {"app/lib.py": LIB["lib.py"], "app/m.py": code, path: text}
        source = SourceConfig(path="app", language="python")
        root = write(tmp_path, files)
        config = Config(project="x", sources=[source], project_root=root)
        graph = GraphBuilder(config, use_cache=False).build()
        assert places(graph, "app.lib.save") == ["app/m.py:5"]

    def test_a_word_sort_is_no_method(self, tmp_path) -> None:
        code = "def go(rows, sort):\n    ask('sort', sort == 1)\n    f(x, sort=True)\n"
        code += "    rows.sort(key=save)\n"
        files = {"lib.py": LIB["lib.py"], "m.py": f"from lib import save\n{code}"}
        assert places(build(tmp_path, files), "lib.save") == []

    @pytest.mark.parametrize(
        "path, use",
        [
            ("common/events.py", "from common.events import on"),
            ("common/__init__.py", "from common import on"),
            ("backend/common/events.py", "from common.events import on"),
            ("events.pyx", "from events import on"),
            # left out by the config
            ("tests/events.py", "from tests.events import on"),
            ("tests/src/deep/events.py", "from events import on"),
            ("app/legacy/events.py", "from events import on"),
            ("app/legacy_events.py", "from legacy_events import on"),
            # a folder that is never read
            ("vendor/events.py", "from vendor.events import on"),
        ],
    )
    def test_code_that_the_config_leaves_out(self, tmp_path, path, use) -> None:
        code = f"from lib import save\n{use}\n\non(save)\n"
        files = {"app/lib.py": LIB["lib.py"], "app/m.py": code}
        source = SourceConfig(
            path="app", language="python", exclude=["legacy"], exclude_dirs=["tests"]
        )

        def warned_in(root: Path) -> list[str]:
            config = Config(project="x", sources=[source], project_root=root)
            graph = GraphBuilder(config, use_cache=False).build()
            assert "legacy" not in str(graph.metadata["unread"])
            assert "tests" not in str(graph.metadata["unread"])
            return places(graph, "app.lib.save")

        assert warned_in(write(tmp_path / "a", files)) == []
        files[path] = "def on(fn):\n    pass\n"
        assert warned_in(write(tmp_path / "b", files)) == ["app/m.py:4"]

    def test_the_project_folder_is_the_package(self, tmp_path) -> None:
        code = "from .lib import save\nfrom shop import on\n\non(save)\n"
        files = {**LIB, "app.py": code, "__init__.py": "on = print\n"}
        graph = build(tmp_path / "shop", files)
        assert users(graph, "lib.save") == {"app.py"}
        assert places(graph, "lib.save") == ["app.py:4"]

    def test_lambdas_inside_each_other(self, tmp_path) -> None:
        code = "sorted([], key=lambda x: " * 12 + "save(x)" + ")" * 12 + "\n"
        assert warned(tmp_path, f"def go():\n    {code}") == []
        # What is checked for a value is counted once per level, not doubled
        scan = python_values._Scan(ast.parse(code))
        assert max(map(len, scan.used.values())) == 12

    def test_a_linked_folder(self, tmp_path) -> None:
        write(tmp_path / "other", {"events.py": "on = print\n"})
        code = "from lib import save\nfrom common.events import on\n\non(save)\n"
        root = write(tmp_path / "shop", {**LIB, "app.py": code})
        try:
            (root / "common").symlink_to(tmp_path / "other", target_is_directory=True)
        except OSError:
            pytest.skip("no links here")
        assert places(build(root, {}), "lib.save") == ["app.py:4"]

    @pytest.mark.parametrize(
        "name", ["builtins", "heapq", "bisect", "operator", "functools"]
    )
    def test_a_module_that_stores(self, tmp_path, name) -> None:
        head = f"from lib import save\nimport {name}\nfrom {name} import put\n"
        code = f"{name}.put(x, save)\nput(x, save)\n"
        assert warned(tmp_path, code, head) == [1, 2]

    @pytest.mark.parametrize(
        "name, use",
        [
            ("atexit.py", "import atexit\n\natexit.register(save)\n"),
            ("tools/ext.py", "from ext import Tool\n\nTool(save)\n"),
            (
                "fastapi.py",
                "from fastapi import Depends\n\n\ndef f(a=Depends(save)): 1\n",
            ),
        ],
    )
    def test_a_file_of_the_project_has_that_name(self, tmp_path, name, use) -> None:
        code = f"from lib import save\n{use}"
        graph = build(tmp_path, {**LIB, name: "x = 1\n", "app.py": code})
        line = next(i for i, s in enumerate(code.split("\n"), 1) if "(save)" in s)
        assert places(graph, "lib.save") == [f"app.py:{line}"]

    @pytest.mark.parametrize(
        "head",
        [
            "from ours import *\nfrom lib import save\n",
            "from lib import save\nfrom ours import print\n",
            "from lib import save\n\nif X:\n    print = make()\n",
            "from lib import save\n\n\ndef print(fn):\n    return fn\n\n\n",
        ],
    )
    def test_a_builtin_that_may_be_replaced(self, tmp_path, head) -> None:
        code = "print(save)\n\n\ndef go():\n    print(save)\n"
        assert warned(tmp_path, code, head) == [1, 5]


# HC-AI | ticket: FDD-TOOL-CODEMAP
class TestTheFunctionGoesOn:
    """Everything else: who gets the function from here is not known."""

    @pytest.mark.parametrize(
        "code, line",
        [
            ("TOOLS = {'a': save}\n", 1),
            ("st.session_state['tools'] = {'a': save}\n", 1),
            ("st.session_state.tools = [save]\n", 1),
            ("bus.hooks['a'] = save\n", 1),
            ("ALL.append(save)\n", 1),
            ("ALL.setdefault('a', []).append(save)\n", 1),
            ("ALL += [save]\n", 1),
            ("A, B = save, 1\n", 1),
            ("quick = partial(save)\n", 1),
            ("GIVEN = [lambda: save()]\n", 1),
            ("LOOP = [f for f in (save, 1)]\n", 1),
            ("class Form:\n    clean = staticmethod(save)\n", 2),
            ("class Kind(Enum):\n    SAVE = (save,)\n", 2),
            ("def go():\n    global ON\n    ON = save\n", 3),
            ("def go():\n    hooks = {'a': save}\n    return hooks\n", 2),
            ("def go():\n    class T:\n        on = save\n\n    return T\n", 3),
            ("def go(self, n):\n    getattr(self, n)(save)\n", 2),
            (
                "def go(self, n):\n    getattr(\n        self,\n        n,\n"
                "    )(\n        save,\n    )\n",
                6,
            ),
            ("order_paid.connect(save)\n", 1),
            ("Signal().connect(save)\n", 1),
            ("REPO.add(save)\n", 1),
            ("add(save)\n", 1),
            ("def go(root):\n    root.after(10, save)\n", 2),
            ("def go(self):\n    self.root.after(10, save)\n", 2),
            ("def go(self):\n    super().__init__(save)\n", 2),
            ("def go():\n    register('a')(save)\n", 2),
            ("def go():\n    yield from [save]\n", 2),
            ("def go(x):\n    match x:\n        case 1:\n            return save\n", 4),
        ],
    )
    def test_the_place_keeps_its_warning(self, tmp_path, code, line) -> None:
        if "match" in code and sys.version_info < (3, 10):
            pytest.skip("not in this Python")
        assert warned(tmp_path, code) == [line]

    def test_a_method(self, tmp_path) -> None:
        code = (
            "class Win:\n    def __init__(self, root):\n"
            "        root.after(10, self.tick)\n\n    def tick(self):\n        pass\n"
        )
        graph = build(tmp_path, {"app.py": code})
        assert users(graph, "app.Win.tick") == {"app.Win.__init__"}
        assert places(graph, "app.Win.tick") == ["app.py:3"]

    @pytest.mark.parametrize(
        "files",
        [
            {"app.py": "from lib import save as keep\n\nTOOLS = [keep]\n"},
            {"app.py": "import lib as tools\n\nTOOLS = [tools.save]\n"},
            {
                "pkg/__init__.py": "from lib import save as keep\n",
                "app.py": "from pkg import keep\n\nTOOLS = [keep]\n",
            },
            {
                "pkg/__init__.py": "from .a import store as keep\n",
                "pkg/a.py": "from lib import save as store\n",
                "app.py": "import pkg\n\nTOOLS = [pkg.keep]\n",
            },
        ],
    )
    def test_under_another_name(self, tmp_path, files) -> None:
        graph = build(tmp_path, {**LIB, **files})
        assert users(graph, "lib.save") == {"app.py"}
        assert places(graph, "lib.save") == ["app.py:3"]

    def test_a_call_of_the_same_function_does_not_hide_it(self, tmp_path) -> None:
        assert warned(tmp_path, "def go(b):\n    save()\n    b.on = save\n") == [3]


# HC-AI | ticket: FDD-TOOL-CODEMAP
class TestAnEdgeExplainsOnePlace:
    """An edge of a handed-on function says nothing about the same name elsewhere."""

    def test_in_all(self, tmp_path) -> None:
        code = "__all__ = ['save', 'keep']\n\nfrom lib import save\n\n%s\n"
        only_all = build(tmp_path / "a", {**LIB, "app.py": code % "print(save)"})
        alias = build(tmp_path / "b", {**LIB, "app.py": code % "keep = save"})
        assert places(only_all, "lib.save") == ["app.py:1"]
        assert places(alias, "lib.save") == ["app.py:5", "app.py:1"]

    @pytest.mark.parametrize("inside", [False, True])
    def test_another_function_of_that_name(self, tmp_path, inside) -> None:
        lines = ["print(save)", "form.save.delay()", "getattr(form, 'save')()"]
        if inside:
            body = "".join(f"    {line}\n" for line in lines)
            code = f"from lib import save\n\ndef go(form):\n{body}"
        else:
            code = "from lib import save\nfrom x import form\n\n" + "\n".join(lines)
        forms = "class Form:\n    def save(self):\n        pass\n"
        graph = build(tmp_path, {**LIB, "forms.py": forms, "app.py": code})
        assert users(graph, "lib.save") == {"app.go" if inside else "app.py"}
        assert places(graph, "forms.Form.save") == ["app.py:5", "app.py:6"]

    def test_through_a_wrapped_function(self, tmp_path) -> None:
        # `load()` has an edge to `_load`. The string is another use.
        files = {
            "data.py": "def _load():\n    pass\n\n\nload = cache(_load)\n",
            "app.py": "import data\n\n\ndef go():\n    data.load()\n"
            "    getattr(data, '_load')()\n",
        }
        graph = build(tmp_path, files)
        assert users(graph, "data._load") == {"data.py", "app.go"}
        assert places(graph, "data._load") == ["data.py:5", "app.py:6"]
