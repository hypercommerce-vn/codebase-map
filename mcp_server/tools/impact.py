# HC-AI | ticket: FDD-TOOL-CODEMAP
"""MCP tool: ``cbm_impact`` — transitive blast radius of a node."""

from __future__ import annotations

from typing import Any

import mcp.types as types

from codebase_map.graph.impact import AFFECTED, ImpactReport
from mcp_server import server as _server
from mcp_server.graph_cache import CACHE, DEFAULT_GRAPH_FILE

DEFAULT_DEPTH = 3
MIN_DEPTH = 1
MAX_DEPTH = 5


TOOL = types.Tool(
    name="cbm_impact",
    description=(
        "Show what is affected (transitively) if this function/class changes. "
        "Use before a refactor to size the blast radius. User asks: 'what "
        "breaks if I change X', 'blast radius of X', 'is it safe to delete X'. "
        "The answer starts with one of three states: [AFFECTED] lists the "
        "users; [NONE FOUND] means the project was searched and no caller was "
        "seen; [UNKNOWN] means CBM cannot tell, with the reason and the places "
        "to look at. Never report [UNKNOWN] as safe or as no impact."
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": (
                    "Function or class name, or a node id. When several "
                    "functions share the name, each is reported. A close name "
                    "is used only when it is the only one, and the answer says so."
                ),
            },
            "graph_file": {
                "type": "string",
                "default": DEFAULT_GRAPH_FILE,
                "description": "Path to Codebase Map graph.json",
            },
            "depth": {
                "type": "integer",
                "default": DEFAULT_DEPTH,
                "minimum": MIN_DEPTH,
                "maximum": MAX_DEPTH,
                "description": (
                    f"Transitive depth (default {DEFAULT_DEPTH}, "
                    f"range {MIN_DEPTH}-{MAX_DEPTH})."
                ),
            },
        },
        "required": ["name"],
    },
)


def _risk_line(report: ImpactReport) -> str:
    """A risk-tier hint matching the ``/cbm-impact`` slash command.

    STACK-102: only a list that can be trusted to be complete gets the low tier.
    """
    count = report.count
    if count > 50:
        return (
            "HIGH RISK — split into smaller PRs: introduce the new API first, "
            "migrate callers incrementally, remove the old surface last."
        )
    if count > 10:
        return (
            "Medium risk — keep this PR focused, add targeted tests for the "
            "affected nodes."
        )
    if report.may_be_incomplete or any(m.status != AFFECTED for m in report.matches):
        return (
            "Not rated — the list may be incomplete. Check the places marked ?? "
            "and the reasons given before sizing this change."
        )
    return "Low risk — few places use it. One PR is fine; test those places."


async def handle(arguments: dict[str, Any]) -> list[types.TextContent]:
    name = arguments["name"]
    graph_file = arguments.get("graph_file", DEFAULT_GRAPH_FILE)
    depth = max(MIN_DEPTH, min(int(arguments.get("depth", DEFAULT_DEPTH)), MAX_DEPTH))

    report = CACHE.get(graph_file).impact_report(name, depth=depth)
    text = report.to_text()
    if report.status == AFFECTED:
        text += f"\n\nRisk at depth {depth}: {_risk_line(report)}"
    return [types.TextContent(type="text", text=text)]


_server.register_tool(TOOL, handle)
