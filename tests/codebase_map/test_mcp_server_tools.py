# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Smoke tests for the MCP server module.

Guards against the ``mcp`` SDK moving under us (2.x removed the
``Server.list_tools`` / ``call_tool`` decorators used by
``mcp_server/server.py``): importing the server must succeed and the five
tools must be registered. Skipped when the optional ``mcp`` extra is absent.
"""

from __future__ import annotations

import pytest

pytest.importorskip("mcp")

EXPECTED_TOOLS = {
    "cbm_query",
    "cbm_search",
    "cbm_impact",
    "cbm_snapshot_diff",
    "cbm_api_catalog",
}


def test_server_imports_and_registers_handlers() -> None:
    import mcp.types as types

    from mcp_server.server import server

    assert types.ListToolsRequest in server.request_handlers
    assert types.CallToolRequest in server.request_handlers


def test_all_five_tools_registered() -> None:
    import mcp_server.tools  # noqa: F401  (triggers tool registration)
    from mcp_server.server import TOOL_REGISTRY

    assert set(TOOL_REGISTRY) == EXPECTED_TOOLS
