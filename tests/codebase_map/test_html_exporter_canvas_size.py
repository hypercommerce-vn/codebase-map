# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Tests for the map's canvas size handling in the exported HTML.

Regression found on the website demo map: a page that loaded while its canvas
had no size (hidden pane or iframe) zoomed to scale 0. Every later transform
was NaN, so the map stayed blank even after it was shown and "Fit" was pressed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from codebase_map.exporters.html_exporter import export_html
from codebase_map.graph.models import Graph, LayerType, Node, NodeType

# On CI a missing node must fail these tests, not skip them.
needs_node = pytest.mark.skipif(
    shutil.which("node") is None and not os.environ.get("CI"), reason="needs node"
)

# Stand-ins for the parts of the page that the size functions touch.
STUBS = """
const graphEl = {clientWidth: 0, clientHeight: 0};
const zooms = [];
let minimaps = 0;
const chain = new Proxy(() => {}, {get: () => () => chain});
const minimapSvg = {
  selectAll: () => { minimaps += 1; return chain; },
  attr: () => chain,
  append: () => chain,
};
const nodes = [];
const updateMinimapViewport = () => {};
const timers = new Map();
let timerId = 0;
const setTimeout = fn => { timers.set(++timerId, fn); return timerId; };
const clearTimeout = id => timers.delete(id);
const settle = () => {
  while (timers.size) {
    const [id, fn] = timers.entries().next().value;
    timers.delete(id);
    fn();
  }
};
const g = {node: () => ({
  getBBox: () => ({x: 0, y: 0, width: 500, height: 400}),
})};
const zoom = {transform: null};
const svg = {transition: () => ({duration: () => ({
  call: (_, transform) => zooms.push(transform),
})})};
const d3 = {zoomIdentity: {
  translate: (x, y) => ({scale: k => ({x, y, k})}),
}};
const show = (w, h) => { graphEl.clientWidth = w; graphEl.clientHeight = h; };
"""


@pytest.fixture()
def html(tmp_path: Path) -> str:
    graph = Graph(project="demo", generated_at="2026-12-23T00:00:00Z")
    graph.add_node(
        Node(
            id="pkg.mod.alpha",
            name="alpha",
            node_type=NodeType.FUNCTION,
            layer=LayerType.UTIL,
            module_domain="other",
            file_path="pkg/mod.py",
            line_start=1,
        )
    )
    return export_html(graph, tmp_path / "index.html").read_text(encoding="utf-8")


def _run(html: str, steps: str) -> dict:
    """Run the page's own size code against the stubs, then the given steps."""
    parts = [STUBS]
    for pattern in (
        r"^let width = .*?^let shownTimer;$",
        r"^function updateMinimap\(\) \{.*?^\}$",
        r"^function fitToScreen\(\) \{.*?^\}$",
        r"^function onCanvasResize\(\) \{.*?^\}$",
    ):
        match = re.search(pattern, html, re.S | re.M)
        assert match, f"not found in exported HTML: {pattern}"
        parts.append(match.group(0))
    parts += [
        steps,
        "console.log(JSON.stringify({width, height, zooms, minimaps, fitWhenShown}));",
    ]
    result = subprocess.run(
        ["node", "-e", "\n".join(parts)], capture_output=True, text=True, check=True
    )
    return json.loads(result.stdout)


@needs_node
class TestCanvasSize:
    def test_hidden_load_uses_a_usable_size_and_does_not_zoom(self, html: str) -> None:
        state = _run(html, "fitToScreen();")
        assert state["width"] > 0 and state["height"] > 0
        assert state["zooms"] == []
        assert state["fitWhenShown"] is True

    def test_map_is_fitted_once_when_first_shown(self, html: str) -> None:
        state = _run(
            html,
            "fitToScreen(); onCanvasResize(); show(1000, 600);"
            "onCanvasResize(); settle(); onCanvasResize(); settle();",
        )
        assert (state["width"], state["height"]) == (1000, 600)
        # 0.8 / max(500/1000, 400/600), centred on the graph's middle
        assert len(state["zooms"]) == 1
        assert state["zooms"][0] == pytest.approx({"x": 200, "y": 60, "k": 1.2})
        assert state["minimaps"] == 1

    def test_pane_that_slides_open_is_fitted_at_its_final_size(self, html: str) -> None:
        state = _run(
            html,
            "fitToScreen(); show(40, 24); onCanvasResize(); show(500, 300);"
            "onCanvasResize(); show(1000, 600); onCanvasResize(); settle();",
        )
        assert len(state["zooms"]) == 1
        assert state["zooms"][0] == pytest.approx({"x": 200, "y": 60, "k": 1.2})
        # Only the last size counts: the earlier waits were cancelled
        assert state["minimaps"] == 1

    def test_hidden_again_before_the_fit_still_fits_later(self, html: str) -> None:
        state = _run(
            html,
            "fitToScreen(); show(1000, 600); onCanvasResize(); show(0, 0);"
            "settle(); show(1000, 600); onCanvasResize(); settle();",
        )
        assert len(state["zooms"]) == 1
        assert state["fitWhenShown"] is False

    def test_minimap_skipped_while_hidden_is_drawn_when_shown(self, html: str) -> None:
        assert _run(html, "updateMinimap();")["minimaps"] == 0
        state = _run(
            html, "updateMinimap(); show(1000, 600); onCanvasResize(); settle();"
        )
        assert state["minimaps"] == 1
        assert state["zooms"] == []

    def test_resize_updates_size_but_keeps_the_users_zoom(self, html: str) -> None:
        state = _run(
            html,
            "show(1000, 600); onCanvasResize(); show(700, 500); onCanvasResize();"
            "settle();",
        )
        assert (state["width"], state["height"]) == (700, 500)
        assert state["zooms"] == []

    def test_hiding_the_canvas_keeps_the_last_real_size(self, html: str) -> None:
        state = _run(
            html, "show(1000, 600); onCanvasResize(); show(0, 0); onCanvasResize();"
        )
        assert (state["width"], state["height"]) == (1000, 600)


def test_page_watches_the_canvas(html: str) -> None:
    assert "new ResizeObserver(onCanvasResize).observe(graphEl);" in html


def test_first_fit_also_waits_for_the_final_size(html: str) -> None:
    timer = "setTimeout(() => {\n  fitWhenShown = true;\n  onCanvasResize();\n}, 3000);"
    assert timer in html
