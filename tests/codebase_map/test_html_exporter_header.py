# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Tests for the HTML exporter header: version badge, stat labels, flow bar.

Regressions found on the website demo map (PR #152 review gate):
the badge said "v2.0", the header said "1 domains", and an empty
"Flows:" row showed when no node had flows.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from codebase_map import __version__
from codebase_map.exporters.html_exporter import export_html
from codebase_map.graph.models import Graph, LayerType, Node, NodeType


def _node(name: str, domain: str = "other", flows: list[str] | None = None) -> Node:
    return Node(
        id=f"pkg.mod.{name}",
        name=name,
        node_type=NodeType.FUNCTION,
        layer=LayerType.UTIL,
        module_domain=domain,
        file_path="pkg/mod.py",
        line_start=1,
        metadata={"flows": flows} if flows else {},
    )


@pytest.fixture()
def html(tmp_path: Path) -> str:
    """Exported HTML for a one-domain graph with no flow annotations."""
    graph = Graph(project="demo", generated_at="2026-11-16T00:00:00Z")
    graph.add_node(_node("alpha"))
    graph.add_node(_node("beta"))
    out = export_html(graph, tmp_path / "index.html")
    return out.read_text(encoding="utf-8")


class TestVersionBadge:
    def test_badge_shows_package_version(self, html: str) -> None:
        assert f'<span class="logo-ver">v{__version__}</span>' in html


def _js_function(html: str, name: str) -> str:
    match = re.search(rf"function {name}\([^)]*\) \{{.*?\n\}}", html, re.S)
    assert match, f"{name}() not found in exported HTML"
    return match.group(0)


def _run_node(script: str) -> object:
    result = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return json.loads(result.stdout)


class TestStatLabels:
    def test_badges_use_singular_aware_helper(self, html: str) -> None:
        assert "statLabel(nodes.length, 'node')" in html
        assert "statLabel(edges.length, 'edge')" in html
        assert "statLabel(domainCount, 'domain')" in html
        assert "</strong> domains`" not in html

    @pytest.mark.parametrize(
        "hardcoded",
        [
            "} routes</span>",
            "} nodes covered",
            "} layers`",
            "} nodes</span>",
            "} results`",
            "} dependencies</span>",
            "} dependents</span>",
            "} edges</span>",
            "</strong> nodes but none",
            "' lines'",
        ],
    )
    def test_no_hardcoded_plural_after_a_count(self, html: str, hardcoded: str) -> None:
        """Every other "<count> <noun>" label on the page goes through plural()."""
        assert hardcoded not in html

    @pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
    def test_helpers_pluralize(self, html: str) -> None:
        script = (
            _js_function(html, "plural")
            + "\n"
            + _js_function(html, "statLabel")
            + "\n"
            + _js_function(html, "countLabel")
            + "\nconsole.log(JSON.stringify(["
            "[0, 1, 2].map(n => statLabel(n, 'domain')),"
            "[0, 1, 2].map(n => plural(n, 'dependency', 'dependencies')),"
            "[1, 2].map(n => countLabel(n, 'line')),"
            "]));"
        )
        assert _run_node(script) == [
            [
                "<strong>0</strong> domains",
                "<strong>1</strong> domain",
                "<strong>2</strong> domains",
            ],
            ["dependencies", "dependency", "dependencies"],
            ["1 line", "2 lines"],
        ]


class TestFlowBar:
    """The first and last tests are guards (they also pass on the old code);
    `test_hidden_attribute_wins_over_flex` is the regression test."""

    def test_flow_bar_starts_hidden(self, html: str) -> None:
        assert '<div id="flow-bar" class="flow-bar" hidden>' in html

    def test_hidden_attribute_wins_over_flex(self, html: str) -> None:
        """`.flow-bar { display: flex }` must not override `[hidden]`."""
        assert re.search(r"\.flow-bar\[hidden\]\s*\{\s*display:\s*none;?\s*\}", html)

    def test_flow_data_still_exported(self, tmp_path: Path) -> None:
        """Nodes with flows still reach the page, so the bar can show."""
        graph = Graph(project="demo", generated_at="2026-11-16T00:00:00Z")
        graph.add_node(_node("checkout", flows=["checkout"]))
        out = export_html(graph, tmp_path / "index.html")
        assert '"flows": ["checkout"]' in out.read_text(encoding="utf-8")


# HC-AI | ticket: FDD-TOOL-CODEMAP
class TestSidebarTree:
    @pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
    def test_object_method_is_listed_without_a_class_node(self, html: str) -> None:
        """`const App = { init() {} }` has methods but no node of its own."""
        nodes = [
            {"id": "a.App.init", "type": "method", "parent_class": "a.App"},
            {"id": "a.Cart", "type": "class", "parent_class": ""},
            {"id": "a.Cart.total", "type": "method", "parent_class": "a.Cart"},
            {"id": "a.run", "type": "function", "parent_class": ""},
        ]
        script = (
            f"const nodes = {json.dumps([{**n, 'domain': 'core'} for n in nodes])};\n"
            + _js_function(html, "buildDomainTree")
            + "\nconst {classes, standalone} = buildDomainTree().core;"
            "console.log(JSON.stringify([standalone.map(n => n.id),"
            "Object.entries(classes).map(([id, c]) => [id, c.methods.map(m => m.id)])"
            "]));"
        )
        assert _run_node(script) == [
            ["a.run", "a.App.init"],
            [["a.Cart", ["a.Cart.total"]]],
        ]

    @pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
    def test_object_methods_of_the_same_name_can_be_told_apart(self, html: str) -> None:
        nodes = [
            {"name": "save", "parent_class": "a.html.Cart"},
            {"name": "run", "parent_class": ""},
        ]
        script = (
            _js_function(html, "standaloneName")
            + f"\nconsole.log(JSON.stringify({json.dumps(nodes)}.map(standaloneName)));"
        )
        assert _run_node(script) == ["Cart.save", "run"]
        assert '<span class="node-name">${standaloneName(n)}</span>' in html
