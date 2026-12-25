# HC-AI | ticket: FDD-TOOL-CODEMAP
"""The CBM-VIBE plugin runs the core with the Python 3.9 that many a Mac has.

CI has no 3.9, so the source is searched for what that version does not know. Where
one is installed, a build runs with it too.
"""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SOURCES = sorted((ROOT / "codebase_map").rglob("*.py"))
BUILD = """
import sys
from pathlib import Path
from codebase_map.config import Config
from codebase_map.graph.builder import GraphBuilder
print(sys.version_info[:2])
graph = GraphBuilder(Config.auto_detect(Path(sys.argv[1])), use_cache=False).build()
print(sorted(graph.nodes))
"""


def test_no_syntax_or_argument_that_python_39_lacks() -> None:
    found = []
    for path in SOURCES:
        tree = ast.parse(path.read_text(encoding="utf-8"), feature_version=(3, 9))
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call):
                continue
            name = getattr(call.func, "id", getattr(call.func, "attr", ""))
            words = {word.arg for word in call.keywords}
            if (name.startswith(("bisect", "insort")) and "key" in words) or (
                name in ("zip", "dataclass") and words & {"strict", "slots", "kw_only"}
            ):
                found.append(f"{path.relative_to(ROOT)}:{call.lineno}")
    assert SOURCES and not found


def test_a_build_with_python_39(tmp_path: Path) -> None:
    text = (
        "function save() {}\nfunction go(n) {\n  return `<b>${save()} ${n}</b>`;\n}\n"
    )
    (tmp_path / "a.js").write_text(text, encoding="utf-8")
    for python in ("python3.9", "/usr/bin/python3"):
        try:
            done = subprocess.run(
                [python, "-B", "-c", BUILD, str(tmp_path)],
                capture_output=True,
                text=True,
                cwd=ROOT,
            )
        except OSError:
            continue
        if done.stdout.startswith("(3, 9)"):
            assert done.stdout.splitlines()[1:] == ["['a.go', 'a.save']"], done.stderr
            return
    pytest.skip("no Python 3.9 here")
