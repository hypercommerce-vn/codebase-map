# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Tests for the comment the "Codebase Map — PR Impact" workflow posts.

The rule they pin: the bot says "Low" only when it could count the effect.
Most cases build the map of a small project before and after a change.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, Callable

import pytest

from codebase_map.config import Config
from codebase_map.graph.builder import GraphBuilder
from codebase_map.graph.query import QueryEngine

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "pr_impact_comment.py"
CONFIG = (
    "project: t\nsources:\n  - {path: app, language: python, base_module: app}\n"
    "output: {dir: docs/function-map, formats: [json]}\n"
)


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("pr_impact_comment", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


bot = _load_script()

CORE = "def save():\n    return 1\n\n\ndef load():\n    return 1\n"
CORE_CHANGED = CORE.replace("return 1", "return 2", 1)
CALLER = "from app.core import save\n\n\ndef view{n}():\n    return save()\n"
USER = CALLER.format(n=0)


def _callers(count: int) -> dict[str, str]:
    """``count`` files with one function each that calls ``save``."""
    return {f"app/v{n}.py": CALLER.format(n=n) for n in range(count)}


Compare = Callable[..., Any]


@pytest.fixture
def compare(tmp_path: Path) -> Compare:
    """Assess the change from one set of files to another."""

    def build(name: str, files: dict[str, str]) -> Any:
        root = tmp_path / name
        for path, text in {**files, "map.yaml": CONFIG}.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
        config = Config.from_yaml(root / "map.yaml")
        graph = GraphBuilder(config, use_cache=False).build()
        return bot.Side(root, QueryEngine(graph))

    def run(
        before: dict[str, str],
        edits: dict[str, str | None],
        moved: dict[str, str] | None = None,
    ) -> Any:
        """``edits``: new text by path, None to delete. ``moved``: {old: new}."""
        moved = moved or {}
        after = {moved.get(path, path): text for path, text in before.items()}
        after.update({p: text for p, text in edits.items() if text is not None})
        changes = [bot.Change("R", new, old) for old, new in moved.items()]
        for path, text in edits.items():
            if text is None:
                del after[path]
            letter = "D" if text is None else "M" if path in before else "A"
            changes.append(bot.Change(letter, path))
        return bot.assess(changes, build("base", before), build("head", after))

    return run


# ── Level ────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "callers, risk",
    [(8, bot.LOW), (9, bot.MEDIUM), (49, bot.MEDIUM), (50, bot.HIGH)],
)
def test_level_counts_changed_and_dependents(
    compare: Compare, callers: int, risk: str
) -> None:
    result = compare(
        {"app/core.py": CORE, **_callers(callers)}, {"app/core.py": CORE_CHANGED}
    )
    # `load` did not change, and each caller counts once
    assert (result.changed, len(result.affected)) == (1, callers)
    assert (result.risk, result.reason) == (risk, "")
    comment = bot.render(result)
    assert f"| Risk | {risk} |" in comment
    assert "| Functions and classes | 1 added or changed, 0 removed |" in comment
    assert f"| Depend on them | {callers} |" in comment
    assert "under 10 is Low, 10 to 50 is Medium, over 50 is High." in comment


def test_dependents_count_even_when_their_file_changed(compare: Compare) -> None:
    """The error this replaces: a change to every file had no dependents."""
    before = {"app/core.py": CORE, **_callers(12)}
    edits = {
        path: text + "\n\ndef extra():\n    pass\n" for path, text in before.items()
    }
    edits["app/core.py"] = CORE_CHANGED
    result = compare(before, edits)
    assert result.changed == 13
    assert len(result.affected) == 12
    assert result.risk.startswith(bot.MEDIUM)


def test_low_says_when_changed_tests_were_not_read(compare: Compare) -> None:
    result = compare(
        {"app/core.py": CORE, "app/v.py": CALLER.format(n=0), "tests/t.py": ""},
        {"app/core.py": CORE_CHANGED, "tests/t.py": "x = 1\n", "docs/a.md": "a"},
    )
    comment = bot.render(result)
    assert "| Risk | 🟢 Low: not counting tests |" in comment
    assert "3 (read by the bot: 1, not read: 1, documents: 1)" in comment
    assert "**Files the bot does not read:**\n- `tests/`: 1" in comment


def test_not_low_when_other_changed_code_was_not_read(compare: Compare) -> None:
    result = compare(
        {"app/core.py": CORE, "app/v.py": USER},
        {"app/core.py": CORE_CHANGED, "mcp_server/s.py": "raise SystemExit\n"},
    )
    comment = bot.render(result)
    assert "| Risk | ❔ Unknown: part of the effect could not be counted |" in comment
    assert "**Files the bot does not read:**\n- `mcp_server/`: 1" in comment


HELPER = CORE.replace("return 1", "return _one()", 1)
HELPER += "\n\n# HC-AI | ticket: X\ndef _one():\n    return 1\n"


@pytest.mark.parametrize(
    "after, changed",
    [
        (HELPER, 2),  # the comment that CLAUDE.md asks for is not code
        ('"""What this file is for."""\n\n' + CORE_CHANGED, 1),
        ("import os\n\n" + CORE.replace("return 1", "return os.sep", 1), 1),
        ("ONE = 1\n\n\n" + CORE.replace("return 1", "return ONE", 1), 1),
        ("# only a comment\n" + CORE, 0),
    ],
)
def test_harmless_lines_outside_functions(
    compare: Compare, after: str, changed: int
) -> None:
    result = compare({"app/core.py": CORE, "app/v.py": USER}, {"app/core.py": after})
    assert (result.risk, result.reason) == (bot.LOW, "")
    assert result.changed == changed
    assert result.affected == (["app.v.view0"] if changed else [])


def test_new_file_without_functions(compare: Compare) -> None:
    before = {"app/core.py": CORE, "app/v.py": USER}
    edits = {"app/core.py": CORE_CHANGED, "app/__init__.py": ""}
    assert compare(before, edits).risk == bot.LOW
    result = compare(before, {**edits, "app/conf.py": "DEBUG = True\n"})
    why = "no function or class in it changed, so the effect is not known"
    assert (result.risk, result.gaps) == (bot.UNKNOWN, [("app/conf.py", why)])


# ── Effects that are easy to miss ────────────────────────────────────
@pytest.mark.parametrize(
    "edits, moved",
    [
        ({"app/core.py": CORE.split("\n\n\n")[1]}, {}),  # `save` removed
        ({"app/core.py": CORE.replace("save", "store")}, {}),  # renamed
        ({"app/core.py": None}, {}),
        ({}, {"app/core.py": "app/core2.py"}),
        ({}, {"app/core.py": "attic/core.py"}),
    ],
)
def test_users_of_code_that_is_gone_are_counted(
    compare: Compare, edits: dict, moved: dict
) -> None:
    result = compare({"app/core.py": CORE, **_callers(60)}, edits, moved)
    assert result.removed
    assert result.risk == bot.HIGH
    # nothing the count misses can make it higher
    assert "may miss" not in bot.render(result)


def test_removed_functions_count(compare: Compare) -> None:
    before = CORE + "".join(f"\n\ndef old{n}():\n    pass\n" for n in range(10))
    result = compare({"app/core.py": before}, {"app/core.py": CORE})
    assert (result.changed, result.removed) == (0, 10)
    assert result.risk.startswith(bot.MEDIUM)


def test_removed_function_whose_user_was_updated(compare: Compare) -> None:
    before = {"app/core.py": "def _a():\n    return 1\n\n\ndef b():\n    return _a()\n"}
    after = before["app/core.py"].replace("_a", "_c")
    before["app/v.py"] = "from app.core import b\n\n\ndef view():\n    return b()\n"
    result = compare(before, {"app/core.py": after})
    assert (result.changed, result.removed, result.affected) == (2, 1, ["app.v.view"])
    assert result.risk == bot.LOW


def test_dependents_within_three_steps(compare: Compare) -> None:
    chain = "\n\n".join(f"def step{n + 1}():\n    return step{n}()\n" for n in range(5))
    before = {"app/core.py": "def step0():\n    return 1\n\n\n" + chain}
    edits = {"app/core.py": before["app/core.py"].replace("return 1", "return 2")}
    result = compare(before, edits)
    assert result.affected == [f"app.core.step{n}" for n in (1, 2, 3)]


def test_low_says_when_users_of_users_may_be_missing(compare: Compare) -> None:
    before = {
        "app/core.py": CORE,
        "app/v.py": USER,
        "app/w.py": "def go(v):\n    return getattr(v, 'view0')()\n",
    }
    result = compare(before, {"app/core.py": CORE_CHANGED})
    assert result.affected == ["app.v.view0"]
    risk = "| Risk | 🟢 Low: not counting some indirect uses |"
    assert risk in bot.render(result)


def test_uses_outside_functions_are_counted_once_per_file(compare: Compare) -> None:
    files = {f"app/m{n}.py": "from app.core import save\n\nX = save()\n" for n in "abc"}
    result = compare({"app/core.py": CORE, **files}, {"app/core.py": CORE_CHANGED})
    assert result.affected == ["app/ma.py", "app/mb.py", "app/mc.py"]


@pytest.mark.parametrize(
    "before, affected",
    [
        ({"app/core.py": CORE + "\n\nX = save()\n"}, ["app/core.py"]),
        (
            {"app/core.py": CORE, "app/api.py": "from app.core import save\n"},
            ["app/api.py"],
        ),
    ],
)
def test_use_without_a_function(compare: Compare, before: dict, affected: list) -> None:
    edits = {"app/core.py": before["app/core.py"].replace("return 1", "return 2", 1)}
    assert compare(before, edits).affected == affected


def test_changed_user_is_counted_once(compare: Compare) -> None:
    edits = {"app/core.py": CORE_CHANGED, "app/v.py": USER.replace("save()", "-save()")}
    result = compare({"app/core.py": CORE, "app/v.py": USER}, edits)
    assert (result.changed, result.affected) == (2, [])


CONSTANT = "LIMIT = 5\n\n\n" + CORE
BASES = """

class Base:
    def start(self):
        return self.run()

    def run(self):
        return 1


class Child(Base):
    def go(self):
        return self.run()

    def run(self):
        return 2
"""


NO_SAVE = CORE.split("\n\n\n")[1]
METHODS = """class A:
    def save(self):
        return 1


class B:
    def save(self):
        return 2
"""
METHOD_USER = """from app.core import A


def view0():
    return A.save(A())
"""


@pytest.mark.parametrize(
    "before, edits, what",
    [
        # an import nobody needs any more still fails
        ({"app/m.py": "from app.core import save\n"}, {}, "app.core.save"),
        (
            {"app/m.py": "from app.core import save\n\nX = save()\n"},
            {},
            "app.core.save",
        ),
        (  # in the same file
            {"app/core.py": CORE + "\n\nX = save()\n"},
            {"app/core.py": NO_SAVE + "\n\nX = save()\n"},
            "app.core.save",
        ),
        (  # the same, and another function has the name
            {"app/core.py": CORE + "\n\nX = save()\n", "app/b.py": CORE},
            {"app/core.py": NO_SAVE + "\n\nX = save()\n"},
            "app.core.save",
        ),
        (  # the user changed, and still calls it
            {"app/v.py": USER},
            {"app/v.py": USER.replace("    return", "    print()\n    return")},
            "app.core.save",
        ),
        ({"app/v.py": USER}, {}, "app.core.save"),
        ({"app/m.py": "import app.core as c\n\nX = c.save()\n"}, {}, "app.core.save"),
        (  # imported from the package, which no longer has it
            {
                "app/__init__.py": "from app.core import save\n",
                "app/m.py": "from app import save\n",
            },
            {"app/__init__.py": ""},
            "app.core.save",
        ),
        (  # imported, and another function has the name
            {"app/m.py": "from app.core import save\n", "app/b.py": CORE},
            {},
            "app.core.save",
        ),
        (  # through the module, and another function has the name
            {
                "app/m.py": "from app import core\n\nX = core.save()\n",
                "app/b.py": CORE,
            },
            {},
            "app.core.save",
        ),
        (  # another method has the name
            {"app/core.py": METHODS, "app/v.py": METHOD_USER},
            {"app/core.py": METHODS.replace("def save", "def store", 1)},
            "app.core.A.save",
        ),
    ],
)
def test_name_of_a_removed_function_still_in_use(
    compare: Compare, before: dict, edits: dict, what: str
) -> None:
    before = {"app/core.py": CORE, **before}
    result = compare(before, {"app/core.py": NO_SAVE, **edits})
    assert result.risk == bot.UNKNOWN
    assert (what, "removed, but something may still use it") in result.gaps


def test_removed_method_that_python_calls(compare: Compare) -> None:
    init = "    def __init__(self, a=1):\n        self.a = a\n\n"
    code = f"class A:\n{init}    def go(self):\n        return 1\n\n\nclass B:\n{init}"
    user = "from app.core import A, B\n\n\ndef view0():\n    return A(1), B(1)\n"
    before = {"app/core.py": code, "app/v.py": user}
    result = compare(before, {"app/core.py": code.replace(init, "", 1)})
    why = "removed, but something may still use it"
    assert (result.risk, result.gaps[0]) == (bot.UNKNOWN, ("app.core.A.__init__", why))


def test_class_removed_with_all_its_uses(compare: Compare) -> None:
    held = "class _A:\n    def __init__(self):\n        self.a = 1\n\n\n"
    before = {"app/core.py": held + CORE.replace("1", "_A()", 1), "app/v.py": USER}
    result = compare(before, {"app/core.py": CORE})
    assert (result.changed, result.removed, result.gaps) == (1, 2, [])
    assert result.risk == bot.LOW


@pytest.mark.parametrize(
    "before, after", [(CORE, CORE + "def (:\n"), (CORE + "def (:\n", CORE)]
)
def test_syntax_error_does_not_remove_or_add_functions(
    compare: Compare, before: str, after: str
) -> None:
    result = compare({"app/core.py": before, "app/v.py": USER}, {"app/core.py": after})
    assert (result.changed, result.removed) == (0, 0)
    assert result.gaps == [("app/core.py", "could not be parsed")]
    assert result.risk == bot.UNKNOWN


def test_code_moved_into_the_tests_is_not_a_test(compare: Compare) -> None:
    before = {"app/core.py": CORE, "app/v.py": USER, "server/s.py": "x = 1\n"}
    result = compare(
        before, {"app/core.py": CORE_CHANGED}, {"server/s.py": "tests/s.py"}
    )
    assert result.risk == bot.UNKNOWN


def test_removed_function_whose_name_lives_elsewhere(compare: Compare) -> None:
    """A moved function: its users import the new one, so nothing is left behind."""
    before = {"app/core.py": CORE, "app/v.py": USER}
    edits = {
        "app/core.py": NO_SAVE,
        "app/new.py": CORE.split("\n\n\n")[0] + "\n",
        "app/v.py": USER.replace("core", "new"),
    }
    result = compare(before, edits)
    assert result.gaps == [("app/v.py", "an import was replaced or dropped")]


CONSTANT = "LIMIT = 5\n\n\n" + CORE
BASES = """

class Base:
    def start(self):
        return self.run()

    def run(self):
        return 1


class Child(Base):
    def go(self):
        return self.run()

    def run(self):
        return 2
"""


@pytest.mark.parametrize(
    "before, edits, moved, what, why",
    [
        (
            {"app/core.py": CONSTANT, "app/v.py": USER},
            {"app/core.py": CONSTANT.replace("5", "0")},
            {},
            "app/core.py",
            "code outside functions changed",
        ),
        (  # the last value wins
            {"app/core.py": "N = 1\nN = 2\n\n\n" + CORE, "app/v.py": USER},
            {"app/core.py": "N = 2\nN = 1\n\n\n" + CORE_CHANGED},
            {},
            "app/core.py",
            "code outside functions changed",
        ),
        (  # hides the built-in from code that looks the same
            {"app/core.py": CORE.replace("1", "max(1, 2)"), "app/v.py": USER},
            {"app/core.py": "max = min\n\n\n" + CORE.replace("1", "max(1, 2)")},
            {},
            "app/core.py",
            "code outside functions changed",
        ),
        (
            {"app/core.py": CORE, "app/v.py": USER},
            {"app/core.py": "print()\n\n\n" + CORE_CHANGED},
            {},
            "app/core.py",
            "code outside functions changed",
        ),
        (  # takes the place of the function above it
            {"app/core.py": CORE, "app/v.py": USER},
            {"app/core.py": CORE_CHANGED + "\n\nload = None\n"},
            {},
            "app/core.py",
            "code outside functions changed",
        ),
        (
            {"app/core.py": CORE, "app/v.py": USER},
            {"app/core.py": CORE_CHANGED + "\n\nfrom json import loads as load\n"},
            {},
            "app/core.py",
            "a new import may change",
        ),
        (  # `xml.dom` is not there without the first one
            {
                "app/core.py": "import xml.dom\nimport xml.sax\n\n\n" + CORE,
                "app/v.py": USER,
            },
            {"app/core.py": "import xml.sax\n\n\n" + CORE_CHANGED},
            {},
            "app/core.py",
            "an import was replaced or dropped",
        ),
        (  # fails on import when the key is missing
            {"app/core.py": "import os\n\n\n" + CORE, "app/v.py": USER},
            {
                "app/core.py": "import os\n\nKEY = os.environ['KEY']\n\n\n"
                + CORE_CHANGED
            },
            {},
            "app/core.py",
            "code outside functions changed",
        ),
        (  # a new constant, and the call that makes it runs on import
            {"app/core.py": CORE, "app/v.py": USER},
            {"app/core.py": "X = print()\n\n\n" + CORE_CHANGED},
            {},
            "app/core.py",
            "code outside functions changed",
        ),
        (
            {"app/core.py": CORE, "app/v.py": USER},
            {"app/core.py": "import functools\n\n\n@functools.cache\n" + CORE},
            {},
            "app/core.py",
            "code outside functions changed",
        ),
        (
            {"app/core.py": CORE, "app/v.py": USER},
            {"app/core.py": None, "app/v.py": "def view0():\n    return 1\n"},
            {},
            "app/core.py",
            "removed or moved",
        ),
        (
            {"app/core.py": CORE, "app/v.py": USER},
            {"app/v.py": USER.replace("core import save", "v import save")},
            {"app/core.py": "app/core2.py"},
            "app/core2.py",
            "removed or moved",
        ),
        (
            {"app/core.py": CORE, "app/v.py": USER},
            {"app/core.py": "def save(:\n"},
            {},
            "app/core.py",
            "could not be parsed",
        ),
        (
            {"app/core.py": CORE, "app/v.py": USER},
            {"app/v.py": "import os\n" + USER},
            {},
            "app/v.py",
            "no function or class in it changed",
        ),
        (
            {"app/a.py": CORE, "app/b.py": CORE, "app/v.py": USER.replace("core", "a")},
            {"app/v.py": USER.replace("core", "b")},
            {},
            "app/v.py",
            "an import was replaced",
        ),
        (  # `view0` looks the same and calls another function
            {"app/core.py": CORE, "app/v.py": USER + CORE},
            {
                "app/v.py": USER.replace("import save", "import load as save")
                + CORE_CHANGED.replace("save", "other")
            },
            {},
            "app/v.py",
            "an import was replaced",
        ),
        (
            {"app/v.py": "from json import loads as f\n\n\n" + CORE + BASES},
            {"app/v.py": "from ast import parse as f\n\n\n" + CORE_CHANGED + BASES},
            {},
            "app/v.py",
            "an import was replaced",
        ),
        (  # the two names swap places
            {
                "app/core.py": CORE,
                "app/v.py": "from app.core import load as g, save as f\n\n\n"
                "def view0():\n    return f() - g()\n\n\n" + CORE,
            },
            {
                "app/v.py": "from app.core import load as f, save as g\n\n\n"
                "def view0():\n    return f() - g()\n\n\n" + CORE_CHANGED
            },
            {},
            "app/v.py",
            "an import was replaced",
        ),
        (
            {"app/v.py": CORE.replace("1", "open('x')") + BASES},
            {
                "app/v.py": "from io import open\n\n\n"
                + CORE.replace("1", "open('x')", 1)
                + BASES
            },
            {},
            "app/v.py",
            "a new import may change",
        ),
        (
            {"app/core.py": CORE, "app/v.py": USER},
            {"app/v.py": "from app.core import *\n" + USER},
            {},
            "app/v.py",
            "a new import may change",
        ),
        (  # `start` of the base class runs the `run` of the derived one
            {"app/core.py": BASES},
            {"app/core.py": BASES.replace("return 2", "return 3")},
            {},
            "app.core.Child.run",
            "may have users the bot cannot see",
        ),
        (  # named as a text, so there is no link to follow
            {"app/core.py": CORE, "app/v.py": USER + "\n\nNAME = getattr(X, 'save')\n"},
            {"app/core.py": CORE_CHANGED},
            {},
            "app.core.save",
            "may have users the bot cannot see",
        ),
        (  # nobody calls it: is it dead, or called in a way CBM does not see?
            {"app/core.py": CORE},
            {"app/core.py": CORE_CHANGED},
            {},
            "app.core.save",
            "may have users the bot cannot see",
        ),
    ],
)
def test_small_count_that_may_miss_something_is_not_low(
    compare: Compare, before: dict, edits: dict, moved: dict, what: str, why: str
) -> None:
    result = compare(before, edits, moved)
    assert result.risk == bot.UNKNOWN
    comment = bot.render(result)
    assert "❔ Unknown: part of the effect could not be counted" in comment
    assert f"- `{what}`: {why}" in comment
    assert "🟢" not in comment


def test_medium_that_may_miss_something_says_so(compare: Compare) -> None:
    result = compare(
        {"app/core.py": CONSTANT, **_callers(12)},
        {"app/core.py": CORE_CHANGED},
    )
    assert "| Risk | 🟡 Medium or higher: part of" in bot.render(result)


# ── Nothing to analyze, or no analysis ───────────────────────────────
SIDE: Any = object()  # never looked at


@pytest.mark.parametrize(
    "changes, base, head, reason",
    [
        (None, SIDE, SIDE, "the list of changed files could not be read"),
        ("app/core.py", None, SIDE, "no usable function map of the base branch"),
        ("app/core.py", SIDE, None, "no usable function map of this pull request"),
    ],
)
def test_failed_analysis_is_unknown(
    changes: Any, base: Any, head: Any, reason: str
) -> None:
    changes = changes and [bot.Change("M", changes)]
    comment = bot.render(bot.assess(changes, base, head))
    assert "| Risk | ❔ Unknown: " in comment
    assert reason in comment
    assert "Low" not in comment
    assert "Functions and classes" not in comment  # no made-up zero


def test_analysis_that_crashes_still_gives_a_comment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Or the comment of an earlier push, maybe "Low", would stay."""

    def crash(*_: Any) -> None:
        raise AttributeError("open_ends")

    monkeypatch.setattr(bot, "assess", crash)
    (tmp_path / "files").write_bytes(b"M\0app/core.py\0")
    out = tmp_path / "comment.md"
    none = str(tmp_path / "missing")
    argv = ["--files", str(tmp_path / "files"), "--base", none, "--head", none]
    assert bot.main([*argv, "--out", str(out)]) == 0
    comment = out.read_text(encoding="utf-8")
    assert "| Risk | ❔ Unknown: the analysis failed |" in comment
    assert "| Changed files | 1 |" in comment


@pytest.mark.parametrize("text", [None, "", "[]", "{}", '{"nodes": [], "edges": []}'])
def test_unusable_map_loads_as_none(tmp_path: Path, text: str | None) -> None:
    if text is not None:
        (tmp_path / bot.GRAPH).parent.mkdir(parents=True)
        (tmp_path / bot.GRAPH).write_text(text)
    assert bot.load_side(tmp_path) is None


def test_only_documents() -> None:
    paths = ("BRIEF.md", "project/board.html", "docs/a/map.PNG", "plugins/x/README.md")
    changes = [bot.Change("M", path) for path in paths]
    # holds even when nothing else could be computed
    comment = bot.render(bot.assess(changes, None, None))
    assert "| Risk | ➖ No code changed: only documents |" in comment
    assert "Low" not in comment


def test_only_files_the_bot_does_not_read(compare: Compare) -> None:
    before = {"app/core.py": CORE, "tests/old.py": ""}
    edits = {"tests/old.py": None, "tests/a.py": "", "ci.yml": "", "docs/a.md": ""}
    comment = bot.render(compare(before, edits))
    assert "❔ Unknown: the bot reads none of the changed files" in comment
    assert "4 (read by the bot: 0, not read: 3, documents: 1)" in comment
    assert "- `tests/`: 2\n- `ci.yml`: 1" in comment
    assert "Low" not in comment


@pytest.mark.parametrize(
    "path",
    [
        "plugins/cbm-vibe/skills/cbm-vibe/SKILL.md",  # part of the product
        "website/src/index.html",
        "docs/active/measure.py",
        "requirements.txt",
    ],
)
def test_not_a_document(path: str) -> None:
    assert not bot.is_document(path)


def test_document_made_from_code_is_a_code_change() -> None:
    change = bot.Change("R", "docs/core.md", "app/core.py")
    assert bot.assess([change], None, None).risk == bot.UNKNOWN


# ── Input and output formats ─────────────────────────────────────────
def test_load_changes(tmp_path: Path) -> None:
    path = tmp_path / "files"
    path.write_bytes(
        "M\0app/tệp.py\0R090\0a.py\0b.py\0C100\0c.py\0d.py\0D\0e.py\0".encode()
    )
    changes = bot.load_changes(path)
    assert changes == [
        bot.Change("M", "app/tệp.py"),
        bot.Change("R", "b.py", "a.py"),
        bot.Change("C", "d.py"),
        bot.Change("D", "e.py"),
    ]
    assert [c.base_path for c in changes] == ["app/tệp.py", "a.py", "", "e.py"]
    path.write_bytes(b"")
    assert bot.load_changes(path) == []
    path.write_bytes(b"M\0")
    assert bot.load_changes(path) is None
    path.write_bytes(b"M\0\xff.py\0")  # a name that is not UTF-8
    assert len(bot.load_changes(path)) == 1
    assert bot.load_changes(tmp_path / "missing") is None


def test_comment_is_found_again_and_stays_short() -> None:
    names = [f"d{i}/a`b\n|c.py" for i in range(12)]
    result = bot.Assessment(bot.UNKNOWN, files=12, not_read=names, affected=names)
    comment = bot.render(result)
    assert comment.startswith("<!-- codebase-map-pr-bot -->\n")
    assert comment.count("- `d") == 20
    assert comment.count("- and 2 more") == 2
    assert "a`b" not in comment


# ── The real commands ────────────────────────────────────────────────
def test_with_real_git_and_generate(tmp_path: Path) -> None:
    """The commands of the workflow give the formats the script reads."""
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    repo = tmp_path / "repo"
    (repo / "app").mkdir(parents=True)

    def run(*command: str) -> bytes:
        done = subprocess.run(command, cwd=repo, env=env, capture_output=True)
        assert done.returncode == 0, done.stderr.decode()
        return done.stdout

    def git(*args: str) -> bytes:
        return run("git", "-c", "user.name=t", "-c", "user.email=t@t", *args)

    (repo / "app" / "core.py").write_text(CORE)
    (repo / "app" / "views.py").write_text(USER)
    (repo / "map.yaml").write_text(CONFIG)
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "base")
    (repo / "app" / "core.py").write_text(CORE_CHANGED)
    git("commit", "-qam", "change")

    base = tmp_path / "base"
    git("worktree", "add", "--detach", str(base), "HEAD~1")
    files = tmp_path / "files"
    files.write_bytes(git("diff", "--name-status", "-z", "-M", "HEAD~1", "HEAD"))
    for root in (repo, base):
        generate = ("-m", "codebase_map", "generate", "-c", str(root / "map.yaml"))
        run(sys.executable, *generate)
    out = tmp_path / "comment.md"
    inputs = ("--files", files, "--base", base, "--head", repo)
    run(sys.executable, str(SCRIPT), *map(str, inputs), "--out", str(out))

    comment = out.read_text(encoding="utf-8")
    assert "| Risk | 🟢 Low |" in comment
    assert "| Depend on them | 1 |\n\n" in comment
    assert "- `app.views.view0`" in comment
