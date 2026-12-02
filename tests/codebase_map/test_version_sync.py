# HC-AI | ticket: FDD-TOOL-CODEMAP
"""The package version must be declared the same everywhere it is hard-coded.

Sources of truth checked here:
- ``pyproject.toml`` ``[project] version``
- ``codebase_map.__version__``
- ``mcp_server.__version__`` (the MCP server reports its own copy)

``tomllib`` only exists from Python 3.11 and the package supports 3.10 with no
extra dependency, so the ``[project]`` table is read with a narrow regex.
"""

import re
from pathlib import Path

import codebase_map
import mcp_server

PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


def _pyproject_version() -> str:
    text = PYPROJECT.read_text(encoding="utf-8")
    # Isolate the [project] table: up to the next table header at line start.
    table = re.search(r"^\[project\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
    assert table, "[project] table not found in pyproject.toml"
    found = re.search(r'^version\s*=\s*"([^"]+)"', table.group(1), re.M)
    assert found, "version not found in [project] table"
    return found.group(1)


def test_pyproject_version_is_parsed():
    assert re.fullmatch(r"\d+\.\d+\.\d+.*", _pyproject_version())


def test_codebase_map_version_matches_pyproject():
    assert codebase_map.__version__ == _pyproject_version()


def test_mcp_server_version_matches_pyproject():
    assert mcp_server.__version__ == _pyproject_version()
