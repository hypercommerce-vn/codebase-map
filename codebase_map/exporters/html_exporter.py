# HC-AI | ticket: FDD-TOOL-CODEMAP
"""HTML Exporter — interactive D3.js force-directed graph visualization."""

from __future__ import annotations

import json
from pathlib import Path

from codebase_map import __version__
from codebase_map.graph.models import Graph

# HC-AI | ticket: FDD-TOOL-CODEMAP
_D3_BUNDLE_PATH = Path(__file__).parent / "d3.v7.min.js"


def _load_d3_bundle() -> str:
    """Load bundled D3.js — offline-capable, no CDN."""
    if _D3_BUNDLE_PATH.exists():
        return _D3_BUNDLE_PATH.read_text(encoding="utf-8")
    # Fallback: CDN (should not happen in production)
    return ""


def export_html(graph: Graph, output_path: str | Path) -> Path:
    """Export graph as interactive HTML with D3.js visualization."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    graph_data = json.dumps(graph.to_dict(), ensure_ascii=False)
    d3_code = _load_d3_bundle()

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # CM-S3-03: Bake pr_diff.json (if present) into HTML for offline PR Diff view
    diff_path = path.parent / "pr_diff.json"
    diff_data = "null"
    if diff_path.exists():
        try:
            diff_data = json.dumps(
                json.loads(diff_path.read_text(encoding="utf-8")),
                ensure_ascii=False,
            )
        except (OSError, ValueError) as exc:
            print(f"[WARN] Could not read pr_diff.json: {exc}")

    html = _build_html(graph_data, graph.project, d3_code, diff_data)

    with open(path, "w", encoding="utf-8") as f:
        f.write(html)

    mode = "bundled" if d3_code else "CDN fallback"
    print(f"[OK] HTML exported: {path} (D3: {mode})")
    return path


def _build_html(
    graph_json: str,
    project_name: str,
    d3_code: str = "",
    diff_json: str = "null",
) -> str:
    """Build the complete HTML visualization page.

    HC-AI | ticket: FDD-TOOL-CODEMAP
    CM-S1 Day 2: top bar (CM-S1-10), sidebar tree (CM-S1-01),
    empty state + accessibility (CM-S1-09).
    CM-S1 Day 3: domain clustering (CM-S1-02).
    CM-S1 Day 4: minimap (CM-S1-06), toolbar (CM-S1-07),
    dual legend (CM-S1-08).
    """
    if d3_code:
        d3_script = f"<script>{d3_code}</script>"
    else:
        d3_script = '<script src="https://d3js.org/d3.v7.min.js"></script>'
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Codebase Map — {project_name}</title>
<style>
/* HC-AI | ticket: FDD-TOOL-CODEMAP */
:root {{
  --hc-primary: #6366f1;
  --bg-canvas: #0d1117;
  --bg-surface: #161b22;
  --bg-surface-hover: #1c2128;
  --bg-elevated: #21262d;
  --border: #30363d;
  --border-focus: #58a6ff;
  --text-primary: #e6edf3;
  --text-secondary: #8b949e;
  --text-muted: #484f58;
}}
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: var(--bg-canvas); color: var(--text-primary); overflow: hidden; }}

/* CM-S1-10: Top bar */
#topbar {{
  height: 48px; background: var(--bg-surface);
  border-bottom: 1px solid var(--border);
  display: flex; align-items: center; padding: 0 16px; gap: 12px;
}}
#topbar .logo-icon {{
  width: 28px; height: 28px; background: var(--hc-primary);
  border-radius: 6px; display: flex; align-items: center;
  justify-content: center; font-size: 14px; font-weight: 700; color: #fff;
  flex-shrink: 0;
}}
#topbar .logo-text {{ font-size: 14px; font-weight: 600; }}
#topbar .logo-ver {{
  font-size: 11px; color: var(--text-muted);
  background: var(--bg-elevated); padding: 2px 6px; border-radius: 4px;
}}
.stat-badge {{
  font-size: 11px; color: var(--text-secondary);
  background: var(--bg-canvas); padding: 4px 10px;
  border-radius: 12px; border: 1px solid var(--border);
}}
.stat-badge strong {{ color: var(--text-primary); }}
#topbar .timestamp {{
  font-size: 11px; color: var(--text-muted); margin-left: auto;
}}

/* Layout */
#app {{ display: flex; flex-direction: column; height: 100vh; }}
#main {{ display: flex; flex: 1; overflow: hidden; }}

/* CM-S1-01: Sidebar */
#sidebar {{
  width: 340px; background: var(--bg-surface);
  border-right: 1px solid var(--border);
  display: flex; flex-direction: column; overflow: hidden; flex-shrink: 0;
  transition: transform .25s ease, width .25s ease;
}}
#graph-container {{ flex: 1; position: relative; }}

/* CM-S3-08: Responsive sidebar — drawer toggle button */
#sidebar-toggle {{
  display: none; position: fixed; top: 8px; left: 8px; z-index: 30;
  width: 36px; height: 36px; border-radius: 8px; border: 1px solid var(--border);
  background: var(--bg-elevated); color: var(--text-primary);
  font-size: 18px; cursor: pointer; align-items: center; justify-content: center;
}}
#sidebar-toggle:hover {{ border-color: var(--border-focus); }}
#sidebar-overlay {{
  display: none; position: fixed; inset: 0; background: rgba(0,0,0,.55);
  z-index: 19;
}}
#sidebar-overlay.active {{ display: block; }}

/* Tablet: collapsible (1024px), Mobile: drawer overlay (768px) */
@media (max-width: 1024px) {{
  #sidebar {{ width: 280px; }}
}}
@media (max-width: 768px) {{
  #sidebar-toggle {{ display: inline-flex; }}
  #topbar {{ padding-left: 52px; }}
  #sidebar {{
    position: fixed; top: 0; left: 0; bottom: 0; width: 84vw; max-width: 320px;
    z-index: 25; transform: translateX(-105%);
    box-shadow: 4px 0 24px rgba(0,0,0,.5);
  }}
  #sidebar.open {{ transform: translateX(0); }}
  #tabbar {{ flex-wrap: wrap; }}
  .view-tab {{ padding: 8px 10px; font-size: 11px; }}
  .view-tab .count {{ font-size: 9px; }}
  .executive-wrap, .diff-wrap {{ padding: 14px 12px; }}
  #detail-panel {{ width: 92vw !important; max-width: 360px; }}
  #minimap {{ display: none !important; }}
  #toolbar {{ left: 50% !important; transform: translateX(-50%); }}
}}

/* Search */
.sidebar-search {{ padding: 12px; border-bottom: 1px solid var(--border); }}
#search-box {{
  width: 100%; padding: 8px 12px 8px 34px;
  background: var(--bg-canvas); border: 1px solid var(--border);
  border-radius: 8px; color: var(--text-primary); font-size: 13px;
  outline: none;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' fill='%238b949e' viewBox='0 0 24 24'%3E%3Cpath d='M15.5 14h-.79l-.28-.27A6.47 6.47 0 0016 9.5 6.5 6.5 0 109.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z'/%3E%3C/svg%3E");
  background-repeat: no-repeat; background-position: 10px center;
}}
#search-box:focus {{ border-color: var(--border-focus); }}
#search-result-count {{
  font-size: 11px; color: var(--text-muted);
  padding: 4px 12px; display: none;
}}

/* Layer filter chips */
.filters {{
  padding: 8px 12px; border-bottom: 1px solid var(--border);
  display: flex; gap: 4px; flex-wrap: wrap;
}}
.chip {{
  display: inline-flex; align-items: center; gap: 4px;
  padding: 3px 10px; font-size: 11px; border-radius: 12px;
  border: 1px solid var(--border); background: transparent;
  color: var(--text-secondary); cursor: pointer;
}}
.chip.active {{ background: var(--hc-primary); border-color: var(--hc-primary); color: #fff; }}
.chip .dot {{ width: 6px; height: 6px; border-radius: 50%; }}
.chip .count {{ font-size: 11px; opacity: .7; }}

/* Domain tree */
#domain-tree {{ flex: 1; overflow-y: auto; padding: 6px; }}
.domain-header {{
  display: flex; align-items: center; gap: 8px;
  padding: 6px 8px; border-radius: 6px; cursor: pointer;
  font-size: 12px; font-weight: 600; color: var(--text-primary);
}}
.domain-header:hover {{ background: var(--bg-surface-hover); }}
.domain-header .arrow {{
  font-size: 11px; color: var(--text-muted);
  width: 16px; text-align: center; transition: transform .15s;
  display: inline-block; flex-shrink: 0;
}}
.domain-header .arrow.open {{ transform: rotate(90deg); }}
.domain-header .domain-dot {{ width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }}
.domain-header .domain-count {{
  font-size: 11px; color: var(--text-muted); margin-left: auto;
  background: var(--bg-canvas); padding: 1px 6px; border-radius: 8px;
}}
.domain-children {{ padding-left: 16px; display: none; }}
.domain-children.open {{ display: block; }}
.node-item {{
  padding: 5px 8px; border-radius: 4px; cursor: pointer;
  font-size: 12px; display: flex; align-items: center; gap: 6px;
}}
.node-item:hover {{ background: var(--bg-surface-hover); }}
.node-item.selected {{
  background: rgba(99,102,241,.15); border-left: 2px solid var(--hc-primary);
}}
.node-item .type-icon {{ font-size: 11px; width: 18px; text-align: center; flex-shrink: 0; }}
.node-item .node-name {{
  color: var(--text-primary); font-weight: 500;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}}
.node-item .node-layer {{ font-size: 11px; color: var(--text-muted); margin-left: auto; flex-shrink: 0; }}
.method-item {{
  font-size: 11px; padding: 3px 8px 3px 28px;
  color: var(--text-secondary); cursor: pointer; border-radius: 4px;
}}
.method-item:hover {{ background: var(--bg-surface-hover); color: var(--text-primary); }}
.method-item.selected {{ color: var(--hc-primary); font-weight: 600; }}
.class-children {{ display: none; }}
.class-children.open {{ display: block; }}

/* HC-AI | ticket: CM-HOTFIX-V2.0.1 (POST-CM-S3-03) — API Catalog empty & list */
.api-catalog-wrap {{ padding: 24px 32px; max-width: 960px; }}
.api-catalog-wrap h2 {{ margin: 0 0 4px 0; font-size: 20px; }}
.api-catalog-wrap .subtitle {{ color: var(--text-muted); font-size: 12px; margin-bottom: 18px; }}
.api-empty {{
  display: flex; flex-direction: column; align-items: center; justify-content: center;
  padding: 48px 24px; border: 1px dashed var(--border); border-radius: 10px;
  background: var(--bg-secondary); color: var(--text-secondary); text-align: center;
}}
.api-empty .es-icon {{ font-size: 40px; margin-bottom: 10px; opacity: .55; }}
.api-empty .es-title {{ font-size: 15px; font-weight: 600; color: var(--text-primary); margin-bottom: 6px; }}
.api-empty .es-hint {{ font-size: 12px; line-height: 1.6; max-width: 480px; }}
.api-empty code {{ background: var(--bg-tertiary); padding: 1px 5px; border-radius: 3px; font-size: 11px; }}
.api-domain {{ margin-bottom: 18px; border: 1px solid var(--border); border-radius: 8px; overflow: hidden; }}
.api-domain .hdr {{ padding: 8px 12px; background: var(--bg-tertiary); font-weight: 600; font-size: 12px; display: flex; justify-content: space-between; }}
.api-domain .route {{ padding: 6px 12px; font-size: 12px; border-top: 1px solid var(--border); font-family: ui-monospace, monospace; color: var(--text-secondary); }}

/* CM-S1-09: Empty state */
.empty-state {{
  text-align: center; padding: 32px 16px;
}}
.empty-state .es-icon {{ font-size: 28px; margin-bottom: 6px; opacity: .5; }}
.empty-state .es-title {{ font-size: 13px; color: var(--text-secondary); margin-bottom: 4px; }}
.empty-state .es-hint {{ font-size: 11px; color: var(--text-muted); }}

/* Detail panel */
#detail-panel {{
  position: absolute; top: 16px; right: 16px; width: 380px;
  background: var(--bg-surface); border: 1px solid var(--border);
  border-radius: 8px; padding: 16px; display: none;
  max-height: 80vh; overflow-y: auto; z-index: 10;
  box-shadow: 0 8px 24px rgba(0,0,0,0.4);
}}
#detail-panel h3 {{ color: var(--border-focus); margin-bottom: 8px; font-size: 14px; }}
#detail-panel .detail-row {{ margin-bottom: 6px; font-size: 12px; }}
#detail-panel .detail-label {{ color: var(--text-secondary); display: inline-block; width: 80px; }}
#detail-panel .detail-value {{ color: var(--text-primary); }}
#detail-panel .section-title {{
  color: #f0883e; font-size: 12px; font-weight: 600;
  margin-top: 12px; margin-bottom: 6px;
  border-top: 1px solid var(--border); padding-top: 8px;
}}
#detail-panel .dep-item {{ font-size: 11px; color: var(--text-primary); padding: 2px 0; cursor: pointer; }}
#detail-panel .dep-item:hover {{ color: var(--border-focus); }}
#close-detail {{
  position: absolute; top: 8px; right: 12px;
  background: none; border: none; color: var(--text-secondary);
  cursor: pointer; font-size: 18px;
}}

/* Legend */
.legend {{
  position: absolute; bottom: 16px; left: 50%; transform: translateX(-50%);
  background: var(--bg-surface); border: 1px solid var(--border);
  border-radius: 8px; padding: 8px 14px;
  display: flex; gap: 14px; font-size: 11px; z-index: 5;
}}
.legend-group {{ display: flex; align-items: center; gap: 8px; }}
.legend-group-title {{
  font-size: 11px; color: var(--text-muted);
  text-transform: uppercase; font-weight: 600;
}}
.legend-item {{ display: flex; align-items: center; gap: 4px; color: var(--text-secondary); }}
.legend-dot {{ width: 8px; height: 8px; border-radius: 50%; }}
.legend-line {{ width: 16px; height: 2px; border-radius: 1px; }}
.legend-line.dashed {{
  background: repeating-linear-gradient(90deg, var(--text-muted) 0 4px, transparent 4px 7px);
}}

/* CM-S1-07: Toolbar */
#toolbar {{
  position: absolute; bottom: 12px; left: 12px; z-index: 15;
  display: flex; gap: 4px; align-items: center;
}}
#toolbar .divider {{
  width: 1px; height: 24px; background: var(--border); margin: 0 4px;
}}
.tool-btn {{
  width: 36px; height: 36px; background: var(--bg-surface);
  border: 1px solid var(--border); border-radius: 8px;
  display: inline-flex; align-items: center; justify-content: center;
  color: var(--text-secondary); cursor: pointer; font-size: 14px;
}}
.tool-btn:hover {{ background: var(--bg-elevated); color: var(--text-primary); }}
.tool-btn.active {{ background: var(--hc-primary); border-color: var(--hc-primary); color: #fff; }}

/* CM-S1-06: Minimap */
#minimap {{
  position: absolute; bottom: 12px; right: 12px; z-index: 15;
  width: 180px; height: 120px; background: var(--bg-surface);
  border: 1px solid var(--border); border-radius: 8px;
  overflow: hidden; box-shadow: 0 4px 12px rgba(0,0,0,.3);
  cursor: pointer;
}}
#minimap svg {{ width: 100%; height: 100%; background: var(--bg-canvas); }}
.minimap-viewport {{
  fill: rgba(99,102,241,.08); stroke: var(--hc-primary);
  stroke-width: 1.5; cursor: move;
}}
.minimap-cluster {{ fill-opacity: 0.15; stroke: none; }}
.minimap-node {{ fill-opacity: 0.6; stroke: none; }}

/* CM-S1-02: Domain cluster backgrounds */
.cluster-bg {{ fill-opacity: 0.04; stroke-opacity: 0.15; stroke-width: 1; pointer-events: none; }}
.cluster-label {{ font-size: 14px; font-weight: 700; fill-opacity: 0.3; pointer-events: none; }}

/* CM-S3-01: Multi-view tab bar */
#tabbar {{
  display: flex; gap: 2px; padding: 6px 12px; background: var(--bg-surface);
  border-bottom: 1px solid var(--border); align-items: center;
}}
.view-tab {{
  display: inline-flex; align-items: center; gap: 6px;
  padding: 6px 12px; border-radius: 6px; font-size: 12px; font-weight: 600;
  color: var(--text-secondary); background: transparent; border: 1px solid transparent;
  cursor: pointer;
}}
.view-tab:hover {{ background: var(--bg-elevated); color: var(--text-primary); }}
.view-tab.active {{
  background: var(--hc-primary); color: #fff; border-color: var(--hc-primary);
}}
.view-tab .count {{
  background: rgba(255,255,255,.18); padding: 1px 6px;
  border-radius: 10px; font-size: 10px;
}}
.view-tab.disabled {{ opacity: .45; cursor: not-allowed; }}
.view-panel {{ display: none; flex: 1; position: relative; overflow: auto; }}
.view-panel.active {{ display: flex; flex-direction: column; }}
.view-placeholder {{
  margin: auto; text-align: center; color: var(--text-muted); padding: 48px;
}}
.view-placeholder h2 {{
  font-size: 18px; color: var(--text-secondary); margin-bottom: 8px;
}}
.view-placeholder code {{
  background: var(--bg-elevated); padding: 2px 8px;
  border-radius: 4px; font-size: 11px; color: var(--border-focus);
}}

/* CM-S3-02: Executive view domain grid */
.executive-wrap {{
  padding: 24px 28px; max-width: 1200px; margin: 0 auto; width: 100%;
}}
.executive-wrap h2 {{
  font-size: 20px; margin-bottom: 6px; color: var(--text-primary);
}}
.executive-wrap .subtitle {{
  color: var(--text-muted); font-size: 13px; margin-bottom: 20px;
}}
.exec-grid {{
  display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 16px;
}}
.exec-card {{
  background: var(--bg-elevated); border: 2px solid var(--border);
  border-radius: 10px; padding: 16px; cursor: pointer;
  transition: transform .15s, border-color .15s;
}}
.exec-card:hover {{ transform: translateY(-2px); }}
.exec-card h3 {{
  font-size: 15px; margin-bottom: 8px; display: flex;
  align-items: center; gap: 8px;
}}
.exec-card h3 .dot {{
  width: 10px; height: 10px; border-radius: 50%;
}}
.exec-card .stats {{
  display: flex; gap: 12px; font-size: 11px; color: var(--text-secondary);
  flex-wrap: wrap;
}}
.exec-card .stats span {{ display: inline-flex; align-items: center; gap: 4px; }}
.exec-card .health-bar {{
  height: 5px; background: var(--border); border-radius: 3px;
  margin-top: 12px; overflow: hidden;
}}
.exec-card .health-fill {{ height: 100%; transition: width .3s; }}
.exec-card .health-label {{
  font-size: 11px; margin-top: 6px; color: var(--text-muted);
  display: flex; justify-content: space-between;
}}

/* CM-S3-07: Detail Panel v2 — 5 blocks */
.dp-block {{
  background: var(--bg-elevated); border: 1px solid var(--border);
  border-radius: 8px; padding: 12px 14px; margin-bottom: 10px;
}}
.dp-block-title {{
  font-size: 11px; font-weight: 700; color: var(--hc-primary);
  text-transform: uppercase; letter-spacing: 0.5px;
  margin-bottom: 8px; display: flex; align-items: center; gap: 6px;
}}
.dp-kv {{ display: grid; grid-template-columns: 90px 1fr; gap: 6px 10px; font-size: 12px; }}
.dp-kv .k {{ color: var(--text-muted); }}
.dp-kv .v {{ color: var(--text-primary); word-break: break-word; }}
.dp-kv .v code {{
  background: var(--bg-canvas); padding: 1px 6px;
  border-radius: 4px; font-size: 11px; color: var(--border-focus);
}}
.dp-pill {{
  display: inline-block; padding: 2px 8px; border-radius: 10px;
  font-size: 10px; font-weight: 600;
}}
.dp-pill.green {{ background: rgba(63,185,80,.15); color: #3fb950; }}
.dp-pill.yellow {{ background: rgba(210,153,34,.15); color: #d29922; }}
.dp-pill.red {{ background: rgba(248,81,73,.15); color: #f85149; }}

/* CM-S3-03: PR Diff view */
.diff-wrap {{ padding: 24px 28px; max-width: 1200px; margin: 0 auto; width: 100%; }}
.diff-wrap h2 {{ font-size: 20px; margin-bottom: 6px; }}
.diff-wrap .subtitle {{ color: var(--text-muted); font-size: 13px; margin-bottom: 16px; }}
.diff-banner {{
  padding: 12px 16px; border-radius: 8px; margin-bottom: 16px;
  display: flex; align-items: center; gap: 12px; font-size: 13px;
  border: 1px solid var(--border);
}}
.diff-banner.green {{ background: rgba(63,185,80,.10); border-color: #3fb950; }}
.diff-banner.yellow {{ background: rgba(210,153,34,.10); border-color: #d29922; }}
.diff-banner.red {{ background: rgba(248,81,73,.10); border-color: #f85149; }}
.diff-banner .icon {{ font-size: 20px; }}
.diff-banner .label {{ font-weight: 600; }}
.diff-legend {{
  display: flex; gap: 14px; flex-wrap: wrap; margin-bottom: 18px;
  font-size: 11px; color: var(--text-secondary);
}}
.diff-legend span {{ display: inline-flex; align-items: center; gap: 5px; }}
.diff-legend .swatch {{
  width: 12px; height: 12px; border-radius: 3px; display: inline-block;
}}
.diff-section {{ margin-bottom: 18px; }}
.diff-section h3 {{
  font-size: 12px; text-transform: uppercase; letter-spacing: .5px;
  color: var(--text-muted); margin-bottom: 8px;
}}
.diff-node {{
  display: inline-block; padding: 4px 10px; margin: 3px;
  border-radius: 4px; font-family: 'SF Mono', Menlo, monospace;
  font-size: 11px; border: 1px solid var(--border); cursor: pointer;
}}
.diff-node:hover {{ filter: brightness(1.2); }}
.diff-node.added    {{ background: rgba(63,185,80,.18); color:#3fb950; border-color:#3fb950; }}
.diff-node.modified {{ background: rgba(210,153,34,.18); color:#d29922; border-color:#d29922; }}
.diff-node.removed  {{ background: rgba(248,81,73,.18); color:#f85149; border-color:#f85149; text-decoration: line-through; }}
.diff-node.impacted {{ background: rgba(88,166,255,.10); color:#58a6ff; border-color:#58a6ff; border-style: dashed; }}
.diff-empty {{ color: var(--text-muted); font-size: 12px; padding: 24px 0; text-align: center; }}

/* CM-S3-04: Flow filter chip */
.flow-bar {{
  display: flex; align-items: center; gap: 8px; padding: 6px 14px;
  background: var(--bg-elevated); border-bottom: 1px solid var(--border);
  font-size: 11px; flex-wrap: wrap;
}}
/* HC-AI | ticket: FDD-TOOL-CODEMAP — `display: flex` above would otherwise
   override the `hidden` attribute and leave an empty "Flows:" row. */
.flow-bar[hidden] {{ display: none; }}
.flow-bar .lbl {{ color: var(--text-muted); }}
.flow-chip {{
  display: inline-flex; align-items: center; gap: 4px;
  padding: 3px 9px; border-radius: 11px; cursor: pointer;
  background: var(--bg-canvas); border: 1px solid var(--border);
  color: var(--text-secondary); font-size: 11px;
}}
.flow-chip:hover {{ border-color: var(--border-focus); }}
.flow-chip.active {{
  background: rgba(88,166,255,.18); border-color: #58a6ff; color: #58a6ff;
}}
.flow-chip .count {{
  font-size: 10px; color: var(--text-muted); padding: 0 4px;
  background: var(--bg-elevated); border-radius: 8px;
}}
.flow-chip.active .count {{ color: #58a6ff; }}

/* CM-S3-05: Breadcrumb */
#breadcrumb {{
  display: flex; align-items: center; gap: 6px;
  padding: 8px 14px; background: var(--bg-elevated);
  border-bottom: 1px solid var(--border); font-size: 12px;
  min-height: 36px;
}}
#breadcrumb .crumb {{
  color: var(--border-focus); cursor: pointer; padding: 2px 6px;
  border-radius: 4px;
}}
#breadcrumb .crumb:hover {{ background: var(--bg-surface-hover); text-decoration: underline; }}
#breadcrumb .crumb.current {{
  color: var(--text-primary); font-weight: 600; cursor: default;
}}
#breadcrumb .crumb.current:hover {{ background: transparent; text-decoration: none; }}
#breadcrumb .sep {{ color: var(--text-muted); font-size: 11px; }}
#breadcrumb .empty-hint {{ color: var(--text-muted); font-style: italic; }}

/* Graph */
svg {{ width: 100%; height: 100%; }}
.link {{ stroke-opacity: 0.3; }}
.link.highlighted {{ stroke-opacity: 0.8; stroke-width: 2px; }}
.node-circle {{ stroke-width: 1.5px; cursor: pointer; }}
.node-circle:hover {{ stroke-width: 3px; }}
.node-label {{ font-size: 11px; fill: var(--text-secondary); pointer-events: none; }}
.node-label.highlighted {{ fill: var(--text-primary); font-weight: 600; }}
</style>
</head>
<body>
<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
<!-- CM-S3-08: Responsive drawer toggle (mobile only) -->
<button id="sidebar-toggle" aria-label="Toggle sidebar">&#9776;</button>
<div id="sidebar-overlay"></div>

<div id="app">
  <!-- CM-S1-10: Top bar -->
  <div id="topbar">
    <div class="logo-icon">CM</div>
    <span class="logo-text">Codebase Map</span>
    <span class="logo-ver">v{__version__}</span>
    <span class="stat-badge" id="stat-nodes"></span>
    <span class="stat-badge" id="stat-edges"></span>
    <span class="stat-badge" id="stat-domains"></span>
    <span class="timestamp" id="timestamp"></span>
  </div>

  <!-- CM-S3-01: Multi-view tab bar -->
  <div id="tabbar" role="tablist" aria-label="Codebase Map views">
    <button class="view-tab active" data-view="graph" role="tab" aria-selected="true">
      &#x1f5fa;&#xfe0f; Graph <span class="count" id="tab-count-graph">0</span>
    </button>
    <button class="view-tab" data-view="executive" role="tab" aria-selected="false">
      &#x1f4ca; Executive <span class="count" id="tab-count-exec">0</span>
    </button>
    <button class="view-tab" data-view="api" role="tab" aria-selected="false">
      &#x1f50c; API Catalog <span class="count" id="tab-count-api">0</span>
    </button>
    <button class="view-tab" data-view="diff" role="tab" aria-selected="false">
      &#x1f500; PR Diff <span class="count" id="tab-count-diff">—</span>
    </button>
  </div>

  <!-- CM-S3-04: Business flow filter chips (hidden if no flows) -->
  <div id="flow-bar" class="flow-bar" hidden>
    <span class="lbl">&#x1f9ed; Flows:</span>
    <div id="flow-chips"></div>
  </div>

  <!-- CM-S3-05: Breadcrumb -->
  <nav id="breadcrumb" aria-label="Breadcrumb navigation">
    <span class="empty-hint">All · click a node to drill down</span>
  </nav>

  <div id="main">
    <!-- CM-S1-01: Sidebar with domain tree -->
    <div id="sidebar">
      <div class="sidebar-search">
        <input type="text" id="search-box" placeholder="Search functions, classes...">
      </div>
      <div class="filters" id="filters"></div>
      <div id="search-result-count"></div>
      <div id="domain-tree"></div>
    </div>

    <div id="graph-container" class="view-panel active" data-view="graph">
      <svg id="svg"></svg>
      <div id="detail-panel">
        <button id="close-detail">&times;</button>
        <div id="detail-content"></div>
      </div>
      <!-- CM-S1-07: Toolbar -->
      <div id="toolbar">
        <button class="tool-btn" id="btn-zoom-in" title="Zoom In">+</button>
        <button class="tool-btn" id="btn-zoom-out" title="Zoom Out">&minus;</button>
        <button class="tool-btn" id="btn-fit" title="Fit to Screen">&#9634;</button>
        <div class="divider"></div>
        <button class="tool-btn" id="btn-labels" title="Toggle Labels">T</button>
        <button class="tool-btn active" id="btn-edges" title="Toggle Edges">&#8596;</button>
        <button class="tool-btn active" id="btn-clusters" title="Toggle Clusters">&#9638;</button>
        <div class="divider"></div>
        <button class="tool-btn" id="btn-export" title="Export PNG">&#128247;</button>
        <button class="tool-btn" id="btn-fullscreen" title="Fullscreen">&#9974;</button>
      </div>
      <!-- CM-S1-08: Dual legend -->
      <div class="legend" id="legend"></div>
      <!-- CM-S1-06: Minimap -->
      <div id="minimap"><svg id="minimap-svg"></svg></div>
    </div>

    <!-- CM-S3-01: Placeholder panels for Day 3+ views -->
    <div class="view-panel" data-view="executive">
      <div class="executive-wrap">
        <h2>&#x1f4ca; Executive View — Domain Health</h2>
        <div class="subtitle">High-level overview cho CEO/PM. Click vào domain card để zoom Graph view.</div>
        <div class="exec-grid" id="exec-grid"></div>
      </div>
    </div>
    <!-- HC-AI | ticket: CM-HOTFIX-V2.0.1 (POST-CM-S3-03) -->
    <div class="view-panel" data-view="api">
      <div class="api-catalog-wrap" id="api-catalog-wrap">
        <h2>&#x1f50c; API Catalog</h2>
        <div class="subtitle">HTTP routes grouped by domain. Source: nodes with <code>type === "route"</code>.</div>
        <div id="api-catalog-host"></div>
      </div>
    </div>
    <!-- CM-S3-03: PR Diff view -->
    <div class="view-panel" data-view="diff">
      <div class="diff-wrap">
        <h2>&#x1f500; PR Diff View</h2>
        <div class="subtitle">Color-coded change impact for the current PR. Source: <code>pr_diff.json</code> generated by <code>codebase-map diff</code>.</div>
        <div id="diff-banner-host"></div>
        <div class="diff-legend">
          <span><i class="swatch" style="background:#3fb950"></i>Added</span>
          <span><i class="swatch" style="background:#d29922"></i>Modified</span>
          <span><i class="swatch" style="background:#f85149"></i>Removed</span>
          <span><i class="swatch" style="background:#58a6ff;border:1px dashed #58a6ff"></i>Impacted (2-hop)</span>
        </div>
        <div id="diff-content"></div>
      </div>
    </div>
  </div>
</div>

{d3_script}
<script>
// HC-AI | ticket: FDD-TOOL-CODEMAP
const DATA = {graph_json};
// CM-S3-03: PR Diff data baked at export time (or null)
const DIFF_DATA = {diff_json};

const LAYER_COLORS = {{
  route: '#f0883e', service: '#3fb950', repository: '#a371f7',
  model: '#f778ba', core: '#79c0ff', worker: '#d29922',
  router: '#f0883e', schema: '#f0883e', util: '#8b949e',
  test: '#6b7280', unknown: '#484f58'
}};
const TYPE_COLORS = {{
  route: '#f0883e', function: '#79c0ff', method: '#3fb950',
  class: '#a371f7', model: '#f778ba', celery_task: '#d29922'
}};
const TYPE_ICONS = {{
  class: '\\u25C6', route: '\\u25CF', method: '\\u0192',
  function: '\\u0192', model: '\\u25C6', celery_task: '\\u25CF'
}};
const DOMAIN_COLORS = {{
  crm: '#3fb950', cdp: '#a371f7', ecommerce: '#f0883e',
  private_traffic: '#58a6ff', core: '#79c0ff', auth: '#d29922',
  billing: '#f778ba'
}};

const nodes = DATA.nodes.map(n => ({{ ...n, id: n.id }}));
const edges = DATA.edges.filter(e =>
  nodes.some(n => n.id === e.source) && nodes.some(n => n.id === e.target)
).map(e => ({{ source: e.source, target: e.target, type: e.type }}));

// CM-S1-10: Top bar stats
// HC-AI | ticket: FDD-TOOL-CODEMAP — singular noun when the count is 1
// ("1 domain", "2 domains"); pass `many` for irregular plurals.
function plural(count, noun, many) {{
  return count === 1 ? noun : (many || noun + 's');
}}
function statLabel(count, noun) {{
  return `<strong>${{count.toLocaleString()}}</strong> ${{plural(count, noun)}}`;
}}
function countLabel(count, noun, many) {{
  return `${{count.toLocaleString()}} ${{plural(count, noun, many)}}`;
}}
const domainCount = DATA.stats.by_domain ? Object.keys(DATA.stats.by_domain).length : 0;
document.getElementById('stat-nodes').innerHTML = statLabel(nodes.length, 'node');
document.getElementById('stat-edges').innerHTML = statLabel(edges.length, 'edge');
document.getElementById('stat-domains').innerHTML = statLabel(domainCount, 'domain');
document.getElementById('timestamp').textContent = `Generated: ${{DATA.generated_at || new Date().toLocaleString()}}`;

// HC-AI | ticket: FDD-TOOL-CODEMAP
// CM-S3-01: Multi-view tab switcher with URL hash sync
const VIEW_KEYS = ['graph', 'executive', 'api', 'diff'];
const routeCount = nodes.filter(n => n.type === 'route').length;
document.getElementById('tab-count-graph').textContent = nodes.length.toLocaleString();
document.getElementById('tab-count-exec').textContent = domainCount;
document.getElementById('tab-count-api').textContent = routeCount.toLocaleString();

// HC-AI | ticket: CM-HOTFIX-V2.0.1 (POLISH-02)
// Minimal HTML escaper used to sanitize domain/route labels before
// embedding in API Catalog markup. Domains come from a controlled
// classifier set today, but we escape defensively to prevent any
// future source from injecting markup into the header.
function htmlEscape(s) {{
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}}

// HC-AI | ticket: CM-HOTFIX-V2.0.1 (POST-CM-S3-03)
// Render API Catalog view. When no routes detected (common for Python-only
// scripts / library-style repos / frontend-only projects), show a friendly
// empty state that explains *why* and hints at config tweaks.
function renderApiCatalog() {{
  const host = document.getElementById('api-catalog-host');
  if (!host) return;
  const routes = nodes.filter(n => n.type === 'route');
  if (routes.length === 0) {{
    host.innerHTML = `
      <div class="api-empty" role="status">
        <div class="es-icon" aria-hidden="true">&#x1f50c;</div>
        <div class="es-title">No HTTP routes detected in this project</div>
        <div class="es-hint">
          Codebase Map found <strong>${{nodes.length.toLocaleString()}}</strong> ${{plural(nodes.length, 'node')}} but none are tagged as routes.
          This is expected for Python library / CLI / worker repos, or if route decorators live outside the scanned paths.<br><br>
          Tips: make sure your <code>codebase-map.yaml</code> <code>include</code> list covers your router/controller directories,
          and that your framework's route decorators (FastAPI <code>@router.get</code>, NestJS <code>@Controller</code>, Express <code>app.get</code>) match the parser.<br><br>
          See <code>docs/active/ONBOARDING.md</code> for configuration examples.
        </div>
      </div>`;
    return;
  }}
  // Group by domain
  const byDomain = {{}};
  for (const r of routes) {{
    const d = r.domain || 'core';
    (byDomain[d] = byDomain[d] || []).push(r);
  }}
  const parts = [];
  for (const d of Object.keys(byDomain).sort()) {{
    const list = byDomain[d];
    parts.push(`<div class="api-domain"><div class="hdr"><span>${{htmlEscape(d)}}</span><span>${{list.length}} ${{plural(list.length, 'route')}}</span></div>` +
      list.map(r => `<div class="route">${{htmlEscape(r.name || r.id || '')}}</div>`).join('') +
      `</div>`);
  }}
  host.innerHTML = parts.join('');
}}
renderApiCatalog();

function parseHash() {{
  const h = window.location.hash.replace(/^#/, '');
  const params = new URLSearchParams(h.replace(/^&/, ''));
  return {{
    view: params.get('view') || 'graph',
    path: params.get('path') || ''
  }};
}}
function writeHash(state) {{
  const params = new URLSearchParams();
  if (state.view && state.view !== 'graph') params.set('view', state.view);
  if (state.path) params.set('path', state.path);
  const next = params.toString();
  const target = next ? '#' + next : '#';
  if (window.location.hash !== target) {{
    history.replaceState(null, '', target);
  }}
}}
function activateView(view) {{
  if (!VIEW_KEYS.includes(view)) view = 'graph';
  document.querySelectorAll('.view-tab').forEach(btn => {{
    const isActive = btn.dataset.view === view;
    btn.classList.toggle('active', isActive);
    btn.setAttribute('aria-selected', isActive ? 'true' : 'false');
  }});
  document.querySelectorAll('.view-panel').forEach(panel => {{
    panel.classList.toggle('active', panel.dataset.view === view);
  }});
  const state = parseHash();
  state.view = view;
  writeHash(state);
}}
document.querySelectorAll('.view-tab').forEach(btn => {{
  btn.addEventListener('click', () => activateView(btn.dataset.view));
}});
// Keyboard 1/2/3/4 to switch tab (when not focused on input)
document.addEventListener('keydown', (e) => {{
  if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA')) return;
  const idx = ['1','2','3','4'].indexOf(e.key);
  if (idx >= 0) activateView(VIEW_KEYS[idx]);
}});
window.addEventListener('hashchange', () => {{
  const s = parseHash();
  activateView(s.view);
  renderBreadcrumb(s.path);
}});

// CM-S3-05: Breadcrumb navigation
const BREADCRUMB_EL = document.getElementById('breadcrumb');
function buildCrumbsFromPath(pathStr) {{
  // path format: "domain/module/Class/method"
  if (!pathStr) return [];
  return pathStr.split('/').filter(Boolean);
}}
function renderBreadcrumb(pathStr) {{
  const parts = buildCrumbsFromPath(pathStr);
  if (!parts.length) {{
    BREADCRUMB_EL.innerHTML = '<span class="empty-hint">All · click a node to drill down</span>';
    return;
  }}
  let html = '<span class="crumb" data-level="0">&#x1f3e0; All</span>';
  parts.forEach((p, i) => {{
    const isLast = i === parts.length - 1;
    html += '<span class="sep">&rsaquo;</span>';
    html += `<span class="crumb ${{isLast ? 'current' : ''}}" data-level="${{i+1}}">${{p}}</span>`;
  }});
  BREADCRUMB_EL.innerHTML = html;
  BREADCRUMB_EL.querySelectorAll('.crumb').forEach(el => {{
    el.addEventListener('click', () => {{
      const lvl = parseInt(el.dataset.level || '0', 10);
      const newPath = parts.slice(0, lvl).join('/');
      const s = parseHash();
      s.path = newPath;
      writeHash(s);
      renderBreadcrumb(newPath);
    }});
  }});
}}
function setBreadcrumbForNode(node) {{
  if (!node) return;
  const segs = [];
  if (node.domain) segs.push(node.domain);
  if (node.parent_class) {{
    segs.push(node.parent_class.split('.').pop());
    segs.push(node.name);
  }} else {{
    segs.push(node.name);
  }}
  const path = segs.join('/');
  const s = parseHash();
  s.path = path;
  writeHash(s);
  renderBreadcrumb(path);
}}
// Backspace = up one level (when not in input)
document.addEventListener('keydown', (e) => {{
  if (e.key !== 'Backspace') return;
  if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA')) return;
  const s = parseHash();
  if (!s.path) return;
  e.preventDefault();
  const parts = buildCrumbsFromPath(s.path);
  parts.pop();
  s.path = parts.join('/');
  writeHash(s);
  renderBreadcrumb(s.path);
}});

// HC-AI | ticket: FDD-TOOL-CODEMAP
// HC-AI | ticket: CM-HOTFIX-V2.0.1 (POST-CM-S3-01)
// CM-S3-02: Executive view — domain health dashboard.
// Health bar now prefers REAL coverage (from `codebase-map coverage` baked
// into `metadata.coverage` on each node); falls back to layer-diversity
// proxy only when no node in the graph carries coverage data.
function renderExecutiveView() {{
  const grid = document.getElementById('exec-grid');
  if (!grid) return;
  // Detect if any node has real coverage data
  const hasCoverage = nodes.some(n => n.metadata && n.metadata.coverage
    && typeof n.metadata.coverage.percent === 'number');
  // Aggregate per domain
  const byDomain = {{}};
  nodes.forEach(n => {{
    const d = n.domain || 'unknown';
    if (!byDomain[d]) {{
      byDomain[d] = {{
        name: d, nodes: 0, routes: 0, classes: 0, methods: 0,
        layers: new Set(),
        covSum: 0, covCount: 0,
      }};
    }}
    byDomain[d].nodes++;
    if (n.type === 'route') byDomain[d].routes++;
    if (n.type === 'class') byDomain[d].classes++;
    if (n.type === 'method') byDomain[d].methods++;
    byDomain[d].layers.add(n.layer);
    const cov = n.metadata && n.metadata.coverage;
    if (cov && typeof cov.percent === 'number') {{
      byDomain[d].covSum += cov.percent;
      byDomain[d].covCount++;
    }}
  }});
  const sorted = Object.values(byDomain).sort((a, b) => b.nodes - a.nodes);
  grid.innerHTML = sorted.map(d => {{
    const color = DOMAIN_COLORS[d.name] || '#8b949e';
    const layerCount = d.layers.size;
    let healthPct, healthLabel, healthTitle;
    if (hasCoverage && d.covCount > 0) {{
      healthPct = Math.round(d.covSum / d.covCount);
      healthLabel = 'Test coverage';
      healthTitle = `Real coverage from pytest-cov: ${{d.covCount}}/${{d.nodes}} ${{plural(d.nodes, 'node')}} covered`;
    }} else {{
      // Fallback: layer-diversity proxy (v2.0 behaviour)
      healthPct = Math.min(100, layerCount * 14);
      healthLabel = hasCoverage ? 'Layer diversity (no cov data)' : 'Layer diversity';
      healthTitle = 'Proxy metric — run `codebase-map coverage` for real test-coverage health';
    }}
    let healthColor = '#3fb950';
    if (healthPct < 40) healthColor = '#f85149';
    else if (healthPct < 70) healthColor = '#d29922';
    const rightLabel = (hasCoverage && d.covCount > 0)
      ? `${{healthPct}}%`
      : `${{layerCount}} ${{plural(layerCount, 'layer')}}`;
    return `
      <div class="exec-card" style="border-color:${{color}}" data-domain="${{htmlEscape(d.name)}}" title="${{htmlEscape(healthTitle)}}">
        <h3><span class="dot" style="background:${{color}}"></span>${{htmlEscape(d.name)}}</h3>
        <div class="stats">
          <span>&#x1f4cd; ${{d.nodes}} ${{plural(d.nodes, 'node')}}</span>
          <span>&#x1f50c; ${{d.routes}} ${{plural(d.routes, 'route')}}</span>
          <span>&#x1f9e9; ${{d.classes}} cls</span>
          <span>&#x192; ${{d.methods}} fn</span>
        </div>
        <div class="health-bar"><div class="health-fill" style="width:${{healthPct}}%;background:${{healthColor}}"></div></div>
        <div class="health-label"><span>${{healthLabel}}</span><span>${{rightLabel}}</span></div>
      </div>
    `;
  }}).join('');
  grid.querySelectorAll('.exec-card').forEach(card => {{
    card.addEventListener('click', () => {{
      const dom = card.dataset.domain;
      // Switch to graph view + filter by clicking the domain in sidebar
      activateView('graph');
      const hdr = document.querySelector(`.domain-header[data-domain="${{dom}}"]`);
      if (hdr) hdr.click();
    }});
  }});
}}

// HC-AI | ticket: FDD-TOOL-CODEMAP
// CM-S3-03: PR Diff view renderer
function renderPRDiffView() {{
  const host = document.getElementById('diff-content');
  const banner = document.getElementById('diff-banner-host');
  const tabCount = document.getElementById('tab-count-diff');
  if (!host) return;
  if (!DIFF_DATA || typeof DIFF_DATA !== 'object') {{
    host.innerHTML = '<div class="diff-empty">No <code>pr_diff.json</code> found in output dir. Run <code>codebase-map diff main --json &gt; docs/function-map/pr_diff.json</code> then re-export.</div>';
    if (tabCount) tabCount.textContent = '—';
    return;
  }}
  const added    = DIFF_DATA.added    || [];
  const modified = DIFF_DATA.modified || DIFF_DATA.changed_nodes || [];
  const removed  = DIFF_DATA.removed  || [];
  const impacted = DIFF_DATA.impacted || DIFF_DATA.impacted_nodes || [];
  const total = added.length + modified.length + removed.length + impacted.length;
  if (tabCount) tabCount.textContent = total.toString();

  // Risk banner — based on impacted count (CM-S2-10 thresholds)
  let risk = 'green', icon = '🟢', label = 'Low risk';
  if (impacted.length > 50) {{ risk = 'red'; icon = '🔴'; label = 'High risk'; }}
  else if (impacted.length >= 10) {{ risk = 'yellow'; icon = '🟡'; label = 'Medium risk'; }}
  banner.innerHTML = `
    <div class="diff-banner ${{risk}}">
      <span class="icon">${{icon}}</span>
      <span class="label">${{label}}</span>
      <span>${{added.length}} added · ${{modified.length}} modified · ${{removed.length}} removed · ${{impacted.length}} impacted</span>
    </div>
  `;

  function nodeChip(n, cls) {{
    const id = (typeof n === 'string') ? n : (n.id || n.name || '?');
    const label = (typeof n === 'string') ? n : (n.name || n.id || '?');
    return `<span class="diff-node ${{cls}}" data-node="${{id}}" title="${{id}}">${{label}}</span>`;
  }}
  function section(title, items, cls) {{
    if (!items.length) return '';
    return `<div class="diff-section"><h3>${{title}} (${{items.length}})</h3>${{items.map(n => nodeChip(n, cls)).join('')}}</div>`;
  }}
  host.innerHTML = [
    section('Added', added, 'added'),
    section('Modified', modified, 'modified'),
    section('Removed', removed, 'removed'),
    section('Impacted (2-hop)', impacted, 'impacted'),
  ].join('') || '<div class="diff-empty">Diff is empty — no changes detected.</div>';

  // Click → jump to graph view + select node
  host.querySelectorAll('.diff-node').forEach(el => {{
    el.addEventListener('click', () => {{
      const id = el.dataset.node;
      activateView('graph');
      const target = nodes.find(n => n.id === id || n.name === id);
      if (target && typeof selectNode === 'function') selectNode(target);
    }});
  }});
}}

// HC-AI | ticket: FDD-TOOL-CODEMAP
// CM-S3-04: Business Flow filter
let activeFlow = null;
function renderFlowBar() {{
  const bar = document.getElementById('flow-bar');
  const host = document.getElementById('flow-chips');
  if (!bar || !host) return;
  const counts = {{}};
  nodes.forEach(n => {{
    const fs = (n.metadata && n.metadata.flows) || [];
    fs.forEach(f => {{ counts[f] = (counts[f] || 0) + 1; }});
  }});
  const flows = Object.keys(counts).sort();
  if (!flows.length) {{ bar.hidden = true; return; }}
  bar.hidden = false;
  host.innerHTML = flows.map(f =>
    `<span class="flow-chip" data-flow="${{f}}">${{f}} <span class="count">${{counts[f]}}</span></span>`
  ).join('');
  host.querySelectorAll('.flow-chip').forEach(chip => {{
    chip.addEventListener('click', () => {{
      const f = chip.dataset.flow;
      if (activeFlow === f) {{
        activeFlow = null;
        chip.classList.remove('active');
      }} else {{
        host.querySelectorAll('.flow-chip').forEach(c => c.classList.remove('active'));
        chip.classList.add('active');
        activeFlow = f;
      }}
      applyFlowHighlight();
    }});
  }});
}}
function applyFlowHighlight() {{
  // Dim non-flow nodes in graph
  const svg = document.getElementById('svg');
  if (!svg) return;
  svg.querySelectorAll('.node-circle').forEach(c => {{
    const id = c.getAttribute('data-id');
    if (!activeFlow) {{
      c.style.opacity = '';
      return;
    }}
    const n = nodes.find(x => x.id === id);
    const fs = (n && n.metadata && n.metadata.flows) || [];
    c.style.opacity = fs.includes(activeFlow) ? '1' : '0.15';
  }});
}}

// HC-AI | ticket: FDD-TOOL-CODEMAP
// CM-S3-08: Responsive sidebar drawer toggle
(() => {{
  const sidebar = document.getElementById('sidebar');
  const toggle = document.getElementById('sidebar-toggle');
  const overlay = document.getElementById('sidebar-overlay');
  if (!sidebar || !toggle || !overlay) return;
  function close() {{ sidebar.classList.remove('open'); overlay.classList.remove('active'); }}
  function open() {{ sidebar.classList.add('open'); overlay.classList.add('active'); }}
  toggle.addEventListener('click', () => {{
    sidebar.classList.contains('open') ? close() : open();
  }});
  overlay.addEventListener('click', close);
  // Auto-close on node selection (mobile)
  sidebar.addEventListener('click', (e) => {{
    if (window.innerWidth <= 768 && e.target.closest('.node-item, .method-item')) close();
  }});
  // ESC to close
  document.addEventListener('keydown', (e) => {{
    if (e.key === 'Escape' && sidebar.classList.contains('open')) close();
  }});
}})();

// Apply initial state from URL
{{
  const init = parseHash();
  activateView(init.view);
  renderBreadcrumb(init.path);
  renderExecutiveView();
  renderPRDiffView();
  renderFlowBar();
}}

// CM-S1-01: Layer filter chips
const filterContainer = document.getElementById('filters');
const layers = [...new Set(nodes.map(n => n.layer))].sort();
let activeFilters = new Set(layers);

layers.forEach(layer => {{
  const chip = document.createElement('button');
  chip.className = 'chip active';
  const dotColor = LAYER_COLORS[layer] || '#484f58';
  const count = nodes.filter(n => n.layer === layer).length;
  chip.innerHTML = `<span class="dot" style="background:${{dotColor}}"></span>${{layer}} <span class="count">${{count}}</span>`;
  chip.onclick = () => {{
    chip.classList.toggle('active');
    if (activeFilters.has(layer)) activeFilters.delete(layer);
    else activeFilters.add(layer);
    updateVisibility();
  }};
  filterContainer.appendChild(chip);
}});

// CM-S1-01: Build domain tree data
function buildDomainTree() {{
  const tree = {{}};
  nodes.forEach(n => {{
    if (!tree[n.domain]) tree[n.domain] = {{ classes: {{}}, standalone: [] }};
    if (n.type === 'class' || n.type === 'model') {{
      if (!tree[n.domain].classes[n.id]) {{
        tree[n.domain].classes[n.id] = {{ node: n, methods: [] }};
      }}
    }} else if (n.parent_class) {{
      const parentId = nodes.find(p => p.name === n.parent_class && p.domain === n.domain);
      const pid = parentId ? parentId.id : n.parent_class;
      if (!tree[n.domain].classes[pid]) {{
        tree[n.domain].classes[pid] = {{ node: parentId || null, methods: [] }};
      }}
      tree[n.domain].classes[pid].methods.push(n);
    }} else {{
      tree[n.domain].standalone.push(n);
    }}
  }});
  // HC-AI | ticket: FDD-TOOL-CODEMAP
  // A method of a plain JS object (const App = {{ init() {{}} }}) has no class node
  // to sit under, so it is listed with the standalone functions.
  Object.values(tree).forEach(({{ classes, standalone }}) => {{
    Object.keys(classes).filter(id => !classes[id].node).forEach(id => {{
      standalone.push(...classes[id].methods);
      delete classes[id];
    }});
  }});
  return tree;
}}

// HC-AI | ticket: FDD-TOOL-CODEMAP
// Without a class row above it, `save` of two objects would look the same.
function standaloneName(n) {{
  return n.parent_class ? `${{n.parent_class.split('.').pop()}}.${{n.name}}` : n.name;
}}

// CM-S1-01: Render domain tree
const domainTreeEl = document.getElementById('domain-tree');
const searchBox = document.getElementById('search-box');
const searchCountEl = document.getElementById('search-result-count');

function renderDomainTree(filter = '') {{
  const tree = buildDomainTree();
  const lowerFilter = filter.toLowerCase();

  // Sort domains by node count descending
  const domainStats = DATA.stats.by_domain || {{}};
  const sortedDomains = Object.keys(tree).sort((a, b) =>
    (domainStats[b] || 0) - (domainStats[a] || 0)
  );

  let totalVisible = 0;
  let html = '';

  sortedDomains.forEach(domain => {{
    const data = tree[domain];
    const domainColor = DOMAIN_COLORS[domain] || '#484f58';
    const allInDomain = [];

    // Collect all nodes in domain for filtering
    Object.values(data.classes).forEach(cls => {{
      if (cls.node) allInDomain.push(cls.node);
      cls.methods.forEach(m => allInDomain.push(m));
    }});
    data.standalone.forEach(n => allInDomain.push(n));

    // Filter by active layers + search
    const visible = allInDomain.filter(n =>
      activeFilters.has(n.layer) &&
      (lowerFilter === '' ||
       n.name.toLowerCase().includes(lowerFilter) ||
       n.id.toLowerCase().includes(lowerFilter))
    );

    if (visible.length === 0 && lowerFilter !== '') return;
    totalVisible += visible.length;
    const domainNodeCount = visible.length || allInDomain.filter(n => activeFilters.has(n.layer)).length;
    const isSearchActive = lowerFilter !== '';

    html += `<div class="domain-group">`;
    html += `<div class="domain-header" data-domain="${{domain}}">`;
    html += `<span class="arrow${{isSearchActive ? ' open' : ''}}">&#9654;</span>`;
    html += `<span class="domain-dot" style="background:${{domainColor}}"></span>`;
    html += `${{domain}}`;
    html += `<span class="domain-count">${{domainNodeCount}}</span>`;
    html += `</div>`;
    html += `<div class="domain-children${{isSearchActive ? ' open' : ''}}">`;

    // Classes with methods
    const visibleClassIds = new Set(visible.map(n => n.id));
    const visibleParents = new Set(visible.filter(n => n.parent_class).map(n => {{
      const p = nodes.find(pp => pp.name === n.parent_class && pp.domain === domain);
      return p ? p.id : n.parent_class;
    }}));

    Object.entries(data.classes).forEach(([cid, cls]) => {{
      if (!cls.node) return;
      const cn = cls.node;
      if (!activeFilters.has(cn.layer)) return;
      const classMatchesSearch = lowerFilter === '' ||
        cn.name.toLowerCase().includes(lowerFilter) ||
        cn.id.toLowerCase().includes(lowerFilter);
      const hasMatchingMethods = cls.methods.some(m =>
        activeFilters.has(m.layer) &&
        (m.name.toLowerCase().includes(lowerFilter) || m.id.toLowerCase().includes(lowerFilter))
      );
      if (lowerFilter !== '' && !classMatchesSearch && !hasMatchingMethods) return;

      const icon = TYPE_ICONS[cn.type] || '\\u0192';
      const iconColor = TYPE_COLORS[cn.type] || '#484f58';
      html += `<div class="node-item" data-id="${{cn.id}}" onclick="selectNodeById('${{cn.id}}')">`;
      html += `<span class="type-icon" style="color:${{iconColor}}">${{icon}}</span>`;
      html += `<span class="node-name" title="${{cn.id}}">${{cn.name}}</span>`;
      html += `<span class="node-layer">${{cn.layer}}</span>`;
      html += `</div>`;

      if (cls.methods.length > 0) {{
        const methodsOpen = isSearchActive && hasMatchingMethods;
        html += `<div class="class-children${{methodsOpen ? ' open' : ''}}" data-class="${{cn.id}}">`;
        cls.methods.forEach(m => {{
          if (!activeFilters.has(m.layer)) return;
          if (lowerFilter !== '' && !m.name.toLowerCase().includes(lowerFilter) && !m.id.toLowerCase().includes(lowerFilter)) return;
          html += `<div class="method-item" data-id="${{m.id}}" onclick="selectNodeById('${{m.id}}')">&#8627; ${{m.name}}</div>`;
        }});
        html += `</div>`;
      }}
    }});

    // Standalone functions/routes
    data.standalone.forEach(n => {{
      if (!activeFilters.has(n.layer)) return;
      if (lowerFilter !== '' && !n.name.toLowerCase().includes(lowerFilter) && !n.id.toLowerCase().includes(lowerFilter)) return;
      const icon = TYPE_ICONS[n.type] || '\\u0192';
      const iconColor = TYPE_COLORS[n.type] || '#484f58';
      html += `<div class="node-item" data-id="${{n.id}}" onclick="selectNodeById('${{n.id}}')">`;
      html += `<span class="type-icon" style="color:${{iconColor}}">${{icon}}</span>`;
      html += `<span class="node-name" title="${{n.id}}">${{standaloneName(n)}}</span>`;
      html += `<span class="node-layer">${{n.layer}}</span>`;
      html += `</div>`;
    }});

    html += `</div></div>`;
  }});

  // CM-S1-09: Empty state
  if (lowerFilter !== '' && totalVisible === 0) {{
    html = `<div class="empty-state">
      <div class="es-icon">&#128269;</div>
      <div class="es-title">No results found</div>
      <div class="es-hint">Try searching by function name, class, or domain</div>
    </div>`;
    searchCountEl.style.display = 'none';
  }} else if (lowerFilter !== '') {{
    searchCountEl.textContent = `${{totalVisible}} ${{plural(totalVisible, 'result')}}`;
    searchCountEl.style.display = 'block';
  }} else {{
    searchCountEl.style.display = 'none';
  }}

  domainTreeEl.innerHTML = html;

  // Attach domain toggle events
  domainTreeEl.querySelectorAll('.domain-header').forEach(hdr => {{
    hdr.addEventListener('click', () => {{
      const arrow = hdr.querySelector('.arrow');
      const children = hdr.nextElementSibling;
      if (children) {{
        arrow.classList.toggle('open');
        children.classList.toggle('open');
      }}
    }});
  }});

  // Attach class toggle events
  domainTreeEl.querySelectorAll('.node-item').forEach(item => {{
    item.addEventListener('click', (e) => {{
      const classChildren = item.nextElementSibling;
      if (classChildren && classChildren.classList.contains('class-children')) {{
        classChildren.classList.toggle('open');
      }}
    }});
  }});
}}

searchBox.addEventListener('input', () => {{
  renderDomainTree(searchBox.value);
  updateGraphVisibility();
}});

function updateGraphVisibility() {{
  nodeG.style('display', d => activeFilters.has(d.layer) ? null : 'none');
  link.style('display', d => activeFilters.has(d.source.layer) && activeFilters.has(d.target.layer) ? null : 'none');
}}

function updateVisibility() {{
  updateGraphVisibility();
  renderDomainTree(searchBox.value);
}}

// Legend — dual groups (CM-S1-08 prep)
const legendEl = document.getElementById('legend');
legendEl.innerHTML = `
  <div class="legend-group">
    <span class="legend-group-title">Type</span>
    <span class="legend-item"><span class="legend-dot" style="background:#f0883e"></span>Route</span>
    <span class="legend-item"><span class="legend-dot" style="background:#a371f7"></span>Class</span>
    <span class="legend-item"><span class="legend-dot" style="background:#3fb950"></span>Method</span>
    <span class="legend-item"><span class="legend-dot" style="background:#79c0ff"></span>Func</span>
    <span class="legend-item"><span class="legend-dot" style="background:#f778ba"></span>Model</span>
    <span class="legend-item"><span class="legend-dot" style="background:#d29922"></span>Task</span>
  </div>
  <div class="legend-group">
    <span class="legend-group-title">Edge</span>
    <span class="legend-item"><span class="legend-line" style="background:var(--text-muted)"></span>calls</span>
    <span class="legend-item"><span class="legend-line dashed"></span>imports</span>
    <span class="legend-item"><span class="legend-line" style="background:#a371f7;height:3px"></span>inherits</span>
  </div>
`;

// D3 Force Graph
const svg = d3.select('#svg');
// HC-AI | ticket: FDD-TOOL-CODEMAP
// The page can load while the canvas has no size (a hidden pane or iframe).
// Lay the graph out for a typical canvas then; onCanvasResize() takes the real
// size once there is one, and follows window resizes and fullscreen.
const graphEl = document.getElementById('graph-container');
let width = graphEl.clientWidth || 1024;
let height = graphEl.clientHeight || 768;
// Work skipped while the canvas is hidden, done once it is shown.
let fitWhenShown = false;
let minimapWhenShown = false;
let shownTimer;

const g = svg.append('g');

const zoom = d3.zoom().scaleExtent([0.1, 8]).on('zoom', (e) => g.attr('transform', e.transform));
svg.call(zoom);

// HC-AI | ticket: FDD-TOOL-CODEMAP
// CM-S1-02: Domain clustering — compute cluster centers
const domains = [...new Set(nodes.map(n => n.domain))];
const clusterCenters = {{}};
const cols = Math.ceil(Math.sqrt(domains.length));
domains.forEach((domain, i) => {{
  const col = i % cols;
  const row = Math.floor(i / cols);
  const spacing = Math.max(width, height) / (cols + 1);
  clusterCenters[domain] = {{
    x: (col + 1) * spacing,
    y: (row + 1) * spacing
  }};
}});

// CM-S1-02: Custom clustering force
function forceCluster(strength) {{
  let nodeData;
  function force(alpha) {{
    for (const d of nodeData) {{
      const center = clusterCenters[d.domain];
      if (!center) continue;
      d.vx += (center.x - d.x) * strength * alpha;
      d.vy += (center.y - d.y) * strength * alpha;
    }}
  }}
  force.initialize = (n) => {{ nodeData = n; }};
  return force;
}}

const simulation = d3.forceSimulation(nodes)
  .force('link', d3.forceLink(edges).id(d => d.id).distance(80).strength(0.3))
  .force('charge', d3.forceManyBody().strength(-120))
  .force('center', d3.forceCenter(width / 2, height / 2))
  .force('collision', d3.forceCollide().radius(20))
  .force('cluster', forceCluster(0.3));

// CM-S1-02: Cluster background rects — drawn first (behind links/nodes)
const clusterG = g.append('g').attr('class', 'clusters');
const clusterPadding = 40;

const clusterRects = clusterG.selectAll('g')
  .data(domains).join('g');

clusterRects.append('rect')
  .attr('class', 'cluster-bg')
  .attr('rx', 16).attr('ry', 16)
  .attr('fill', d => DOMAIN_COLORS[d] || '#484f58')
  .attr('stroke', d => DOMAIN_COLORS[d] || '#484f58');

clusterRects.append('text')
  .attr('class', 'cluster-label')
  .attr('fill', d => DOMAIN_COLORS[d] || '#484f58')
  .text(d => {{
    const count = nodes.filter(n => n.domain === d).length;
    return `${{d}} (${{count}})`;
  }});

function updateClusters() {{
  clusterRects.each(function(domain) {{
    const domainNodes = nodes.filter(n => n.domain === domain && n.x != null);
    if (domainNodes.length === 0) return;
    const xs = domainNodes.map(n => n.x);
    const ys = domainNodes.map(n => n.y);
    const x1 = Math.min(...xs) - clusterPadding;
    const y1 = Math.min(...ys) - clusterPadding;
    const x2 = Math.max(...xs) + clusterPadding;
    const y2 = Math.max(...ys) + clusterPadding;
    const sel = d3.select(this);
    sel.select('rect')
      .attr('x', x1).attr('y', y1)
      .attr('width', x2 - x1).attr('height', y2 - y1);
    sel.select('text')
      .attr('x', x1 + 12).attr('y', y1 + 22);
  }});
}}

// CM-S1-08: Edge styles match dual legend (calls=solid, imports=dashed, inherits=thick)
const link = g.append('g').selectAll('line')
  .data(edges).join('line')
  .attr('class', 'link')
  .attr('stroke', d => d.type === 'inherits' ? '#a371f7' : '#30363d')
  .attr('stroke-width', d => d.type === 'inherits' ? 2 : 1)
  .attr('stroke-dasharray', d => d.type === 'imports' ? '4 3' : null);

const nodeG = g.append('g').selectAll('g')
  .data(nodes).join('g')
  .call(d3.drag()
    .on('start', (e, d) => {{ if (!e.active) simulation.alphaTarget(0.3).restart(); d.fx = d.x; d.fy = d.y; }})
    .on('drag', (e, d) => {{ d.fx = e.x; d.fy = e.y; }})
    .on('end', (e, d) => {{ if (!e.active) simulation.alphaTarget(0); d.fx = null; d.fy = null; }})
  );

nodeG.append('circle')
  .attr('class', 'node-circle')
  .attr('data-id', d => d.id)
  .attr('r', d => d.type === 'class' || d.type === 'model' ? 8 : d.type === 'route' ? 7 : 5)
  .attr('fill', d => TYPE_COLORS[d.type] || '#484f58')
  .attr('stroke', d => LAYER_COLORS[d.layer] || '#484f58')
  .on('click', (e, d) => selectNode(d));

nodeG.append('text')
  .attr('class', 'node-label')
  .attr('dx', 12)
  .attr('dy', 4)
  .text(d => d.name);

simulation.on('tick', () => {{
  link
    .attr('x1', d => d.source.x).attr('y1', d => d.source.y)
    .attr('x2', d => d.target.x).attr('y2', d => d.target.y);
  nodeG.attr('transform', d => `translate(${{d.x}},${{d.y}})`);
  updateClusters();
}});

// Node selection & detail
let selectedNode = null;

window.selectNodeById = function(id) {{
  const node = nodes.find(n => n.id === id);
  if (node) selectNode(node);
}};

function selectNode(d) {{
  selectedNode = d;
  // CM-S3-05: sync breadcrumb to selected node
  setBreadcrumbForNode(d);

  const connectedIds = new Set();
  connectedIds.add(d.id);
  edges.forEach(e => {{
    const sid = typeof e.source === 'object' ? e.source.id : e.source;
    const tid = typeof e.target === 'object' ? e.target.id : e.target;
    if (sid === d.id) connectedIds.add(tid);
    if (tid === d.id) connectedIds.add(sid);
  }});

  nodeG.select('circle').attr('opacity', n => connectedIds.has(n.id) ? 1 : 0.15);
  nodeG.select('text').classed('highlighted', n => connectedIds.has(n.id));

  // CM-S1-02: Dim unrelated clusters
  const connectedDomains = new Set();
  connectedIds.forEach(id => {{
    const n = nodes.find(nn => nn.id === id);
    if (n) connectedDomains.add(n.domain);
  }});
  clusterRects.attr('opacity', dm => connectedDomains.has(dm) ? 1 : 0.15);

  link.classed('highlighted', e => {{
    const sid = typeof e.source === 'object' ? e.source.id : e.source;
    const tid = typeof e.target === 'object' ? e.target.id : e.target;
    return sid === d.id || tid === d.id;
  }}).attr('stroke', e => {{
    const sid = typeof e.source === 'object' ? e.source.id : e.source;
    return sid === d.id ? '#3fb950' : '#f0883e';
  }}).attr('opacity', e => {{
    const sid = typeof e.source === 'object' ? e.source.id : e.source;
    const tid = typeof e.target === 'object' ? e.target.id : e.target;
    return (sid === d.id || tid === d.id) ? 1 : 0.1;
  }});

  const deps = edges.filter(e => {{ const sid = typeof e.source === 'object' ? e.source.id : e.source; return sid === d.id; }});
  const dependents = edges.filter(e => {{ const tid = typeof e.target === 'object' ? e.target.id : e.target; return tid === d.id; }});

  const panel = document.getElementById('detail-panel');
  const content = document.getElementById('detail-content');
  // HC-AI | ticket: FDD-TOOL-CODEMAP
  // CM-S3-07: Detail Panel v2 — 5 blocks (Identity / Signature / Relationships / Quality / Metadata)
  const meta = d.metadata || {{}};
  const cov = meta.coverage;
  const covPct = (cov && cov.percent != null) ? Math.round(cov.percent) : null;
  let covPill = '';
  if (covPct != null) {{
    const cls = covPct >= 80 ? 'green' : covPct >= 60 ? 'yellow' : 'red';
    covPill = `<span class="dp-pill ${{cls}}">${{covPct}}%</span>`;
  }}
  const impactCount = (typeof d.id === 'string')
    ? edges.filter(e => {{
        const sid = typeof e.source === 'object' ? e.source.id : e.source;
        const tid = typeof e.target === 'object' ? e.target.id : e.target;
        return sid === d.id || tid === d.id;
      }}).length
    : 0;
  content.innerHTML = `
    <h3 style="color:${{TYPE_COLORS[d.type] || 'var(--text-primary)'}}">${{d.name}}</h3>

    <div class="dp-block">
      <div class="dp-block-title">&#x2460; Identity</div>
      <div class="dp-kv">
        <span class="k">Name</span><span class="v"><code>${{d.name}}</code></span>
        <span class="k">Type</span><span class="v" style="color:${{TYPE_COLORS[d.type]}}">${{d.type}}</span>
        <span class="k">Layer</span><span class="v">${{d.layer}}</span>
        <span class="k">Domain</span><span class="v" style="color:${{DOMAIN_COLORS[d.domain] || 'inherit'}}">${{d.domain || '—'}}</span>
        <span class="k">Location</span><span class="v"><code>${{d.file}}:${{d.line_start}}</code></span>
      </div>
    </div>

    <div class="dp-block">
      <div class="dp-block-title">&#x2461; Signature</div>
      <div class="dp-kv">
        <span class="k">Params</span><span class="v">${{(d.params && d.params.length) ? d.params.join(', ') : '<em style="color:var(--text-muted)">none</em>'}}</span>
        <span class="k">Returns</span><span class="v">${{d.return_type || '<em style="color:var(--text-muted)">—</em>'}}</span>
        ${{d.parent_class ? `<span class="k">Parent</span><span class="v"><code>${{d.parent_class}}</code></span>` : ''}}
        ${{d.decorators && d.decorators.length ? `<span class="k">Decorators</span><span class="v">${{d.decorators.map(x => '<code>@' + x + '</code>').join(' ')}}</span>` : ''}}
      </div>
    </div>

    <div class="dp-block">
      <div class="dp-block-title">&#x2462; Relationships</div>
      <div class="dp-kv">
        <span class="k">Calls</span><span class="v">${{deps.length}} ${{plural(deps.length, 'dependency', 'dependencies')}}</span>
        <span class="k">Called by</span><span class="v">${{dependents.length}} ${{plural(dependents.length, 'dependent')}}</span>
        <span class="k">Impact</span><span class="v">${{impactCount}} ${{plural(impactCount, 'edge')}}</span>
      </div>
      ${{deps.length ? `<div style="margin-top:8px; font-size:11px; color:var(--text-muted);">&#x2192; ${{deps.slice(0,5).map(e => {{ const tid = typeof e.target === 'object' ? e.target.id : e.target; const tname = tid.split('.').pop(); return `<span class="dep-item" style="display:inline-block; padding:1px 6px;" onclick="selectNodeById('${{tid}}')">${{tname}}</span>`; }}).join(' ')}}</div>` : ''}}
      ${{dependents.length ? `<div style="margin-top:4px; font-size:11px; color:var(--text-muted);">&#x2190; ${{dependents.slice(0,5).map(e => {{ const sid = typeof e.source === 'object' ? e.source.id : e.source; const sname = sid.split('.').pop(); return `<span class="dep-item" style="display:inline-block; padding:1px 6px;" onclick="selectNodeById('${{sid}}')">${{sname}}</span>`; }}).join(' ')}}</div>` : ''}}
    </div>

    <div class="dp-block">
      <div class="dp-block-title">&#x2463; Quality</div>
      <div class="dp-kv">
        <span class="k">Coverage</span><span class="v">${{covPill || '<em style="color:var(--text-muted)">N/A</em>'}}</span>
        <span class="k">LOC</span><span class="v">${{d.line_end && d.line_start ? countLabel(d.line_end - d.line_start + 1, 'line') : '—'}}</span>
        <span class="k">Docstring</span><span class="v">${{d.docstring ? 'yes' : '<em style="color:var(--text-muted)">none</em>'}}</span>
      </div>
      ${{d.docstring ? `<div style="margin-top:8px; font-size:11px; color:var(--text-secondary); font-style:italic;">${{d.docstring.substring(0, 180)}}${{d.docstring.length > 180 ? '…' : ''}}</div>` : ''}}
    </div>

    <div class="dp-block">
      <div class="dp-block-title">&#x2464; Metadata</div>
      <div class="dp-kv">
        ${{meta.fdd ? `<span class="k">FDD</span><span class="v"><code>${{meta.fdd}}</code></span>` : '<span class="k">FDD</span><span class="v"><em style="color:var(--text-muted)">unlinked</em></span>'}}
        ${{meta.language ? `<span class="k">Language</span><span class="v">${{meta.language}}</span>` : ''}}
        ${{meta.flows && meta.flows.length ? `<span class="k">Flows</span><span class="v">${{meta.flows.join(', ')}}</span>` : ''}}
      </div>
    </div>
  `;
  panel.style.display = 'block';

  // Highlight in sidebar
  domainTreeEl.querySelectorAll('.node-item, .method-item').forEach(el => {{
    el.classList.remove('selected');
  }});
  const item = domainTreeEl.querySelector(`[data-id="${{d.id}}"]`);
  if (item) {{
    item.classList.add('selected');
    item.scrollIntoView({{ block: 'nearest' }});
    // Auto-expand parent domain + class
    const domainGroup = item.closest('.domain-children');
    if (domainGroup && !domainGroup.classList.contains('open')) {{
      domainGroup.classList.add('open');
      const arrow = domainGroup.previousElementSibling?.querySelector('.arrow');
      if (arrow) arrow.classList.add('open');
    }}
    const classGroup = item.closest('.class-children');
    if (classGroup && !classGroup.classList.contains('open')) {{
      classGroup.classList.add('open');
    }}
  }}
}}

document.getElementById('close-detail').onclick = () => {{
  document.getElementById('detail-panel').style.display = 'none';
  nodeG.select('circle').attr('opacity', 1);
  nodeG.select('text').classed('highlighted', false);
  link.classed('highlighted', false).attr('stroke', '#30363d').attr('opacity', 1);
  clusterRects.attr('opacity', 1);
  selectedNode = null;
  domainTreeEl.querySelectorAll('.node-item, .method-item').forEach(el => el.classList.remove('selected'));
}};

// Double-click to zoom to node
nodeG.on('dblclick', (e, d) => {{
  e.stopPropagation();
  svg.transition().duration(500).call(
    zoom.transform,
    d3.zoomIdentity.translate(width / 2, height / 2).scale(2).translate(-d.x, -d.y)
  );
}});

// Initial render
renderDomainTree();

// HC-AI | ticket: FDD-TOOL-CODEMAP
// CM-S1-07: Toolbar functionality
let showLabels = false;
let showEdges = true;
let showClusters = true;

function fitToScreen() {{
  // Zooming a canvas of size 0 leaves a NaN transform that nothing can undo.
  if (!graphEl.clientWidth || !graphEl.clientHeight) {{
    fitWhenShown = true;
    return;
  }}
  const bounds = g.node().getBBox();
  if (bounds.width === 0 || bounds.height === 0) return;
  const fullWidth = bounds.width;
  const fullHeight = bounds.height;
  const midX = bounds.x + fullWidth / 2;
  const midY = bounds.y + fullHeight / 2;
  const scale = 0.8 / Math.max(fullWidth / width, fullHeight / height);
  const tx = width / 2 - scale * midX;
  const ty = height / 2 - scale * midY;
  svg.transition().duration(750).call(
    zoom.transform,
    d3.zoomIdentity.translate(tx, ty).scale(scale)
  );
}}

document.getElementById('btn-zoom-in').onclick = () => {{
  svg.transition().duration(300).call(zoom.scaleBy, 1.5);
}};
document.getElementById('btn-zoom-out').onclick = () => {{
  svg.transition().duration(300).call(zoom.scaleBy, 0.67);
}};
document.getElementById('btn-fit').onclick = fitToScreen;

document.getElementById('btn-labels').onclick = function() {{
  showLabels = !showLabels;
  this.classList.toggle('active', showLabels);
  nodeG.selectAll('.node-label').style('display', showLabels ? null : 'none');
}};
document.getElementById('btn-edges').onclick = function() {{
  showEdges = !showEdges;
  this.classList.toggle('active', showEdges);
  link.style('display', showEdges ? null : 'none');
}};
document.getElementById('btn-clusters').onclick = function() {{
  showClusters = !showClusters;
  this.classList.toggle('active', showClusters);
  clusterG.style('display', showClusters ? null : 'none');
}};

document.getElementById('btn-export').onclick = () => {{
  const svgEl = document.getElementById('svg');
  const serializer = new XMLSerializer();
  const svgStr = serializer.serializeToString(svgEl);
  const canvas = document.createElement('canvas');
  canvas.width = width * 2;
  canvas.height = height * 2;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#0d1117';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  const img = new Image();
  img.onload = () => {{
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    const a = document.createElement('a');
    a.download = 'codebase-map.png';
    a.href = canvas.toDataURL('image/png');
    a.click();
  }};
  img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svgStr);
}};

document.getElementById('btn-fullscreen').onclick = () => {{
  const el = document.getElementById('graph-container');
  if (!document.fullscreenElement) {{
    el.requestFullscreen().catch(() => {{}});
  }} else {{
    document.exitFullscreen();
  }}
}};

// Labels hidden by default
nodeG.selectAll('.node-label').style('display', 'none');

// HC-AI | ticket: FDD-TOOL-CODEMAP
// CM-S1-06: Minimap — overview + viewport indicator
const minimapSvg = d3.select('#minimap-svg');
const mmWidth = 180;
const mmHeight = 120;
let currentTransform = d3.zoomIdentity;

// Track zoom transform
const originalZoomHandler = zoom.on('zoom');
zoom.on('zoom', (e) => {{
  g.attr('transform', e.transform);
  currentTransform = e.transform;
  updateMinimapViewport();
}});

function updateMinimap() {{
  if (!graphEl.clientWidth || !graphEl.clientHeight) {{
    minimapWhenShown = true;
    return;
  }}
  minimapSvg.selectAll('*').remove();
  const bounds = g.node().getBBox();
  if (bounds.width === 0) return;
  const pad = 40;
  const vbX = bounds.x - pad;
  const vbY = bounds.y - pad;
  const vbW = bounds.width + pad * 2;
  const vbH = bounds.height + pad * 2;
  minimapSvg.attr('viewBox', `${{vbX}} ${{vbY}} ${{vbW}} ${{vbH}}`);

  // Draw cluster backgrounds on minimap
  const domainBounds = {{}};
  nodes.forEach(n => {{
    if (n.x == null) return;
    if (!domainBounds[n.domain]) {{
      domainBounds[n.domain] = {{ x1: n.x, y1: n.y, x2: n.x, y2: n.y }};
    }} else {{
      const b = domainBounds[n.domain];
      b.x1 = Math.min(b.x1, n.x);
      b.y1 = Math.min(b.y1, n.y);
      b.x2 = Math.max(b.x2, n.x);
      b.y2 = Math.max(b.y2, n.y);
    }}
  }});
  Object.entries(domainBounds).forEach(([domain, b]) => {{
    const color = DOMAIN_COLORS[domain] || '#484f58';
    minimapSvg.append('rect')
      .attr('class', 'minimap-cluster')
      .attr('x', b.x1 - 20).attr('y', b.y1 - 20)
      .attr('width', b.x2 - b.x1 + 40).attr('height', b.y2 - b.y1 + 40)
      .attr('rx', 4).attr('fill', color);
  }});

  // Draw nodes as small dots
  nodes.forEach(n => {{
    if (n.x == null) return;
    const color = TYPE_COLORS[n.type] || '#484f58';
    minimapSvg.append('circle')
      .attr('class', 'minimap-node')
      .attr('cx', n.x).attr('cy', n.y)
      .attr('r', vbW / 120)
      .attr('fill', color);
  }});

  // Viewport indicator rect
  minimapSvg.append('rect')
    .attr('class', 'minimap-viewport')
    .attr('id', 'mm-viewport');

  updateMinimapViewport();
}}

function updateMinimapViewport() {{
  const vp = minimapSvg.select('#mm-viewport');
  if (vp.empty()) return;
  const t = currentTransform;
  const vpX = -t.x / t.k;
  const vpY = -t.y / t.k;
  const vpW = width / t.k;
  const vpH = height / t.k;
  vp.attr('x', vpX).attr('y', vpY).attr('width', vpW).attr('height', vpH);
}}

// Minimap click to pan
document.getElementById('minimap').addEventListener('click', (e) => {{
  const mmEl = document.getElementById('minimap-svg');
  const rect = mmEl.getBoundingClientRect();
  const svgVB = mmEl.viewBox.baseVal;
  if (!svgVB || svgVB.width === 0) return;
  const clickX = svgVB.x + (e.clientX - rect.left) / rect.width * svgVB.width;
  const clickY = svgVB.y + (e.clientY - rect.top) / rect.height * svgVB.height;
  const t = currentTransform;
  const newX = width / 2 - clickX * t.k;
  const newY = height / 2 - clickY * t.k;
  svg.transition().duration(500).call(
    zoom.transform,
    d3.zoomIdentity.translate(newX, newY).scale(t.k)
  );
}});

// Update minimap after simulation settles
simulation.on('end', updateMinimap);

// HC-AI | ticket: FDD-TOOL-CODEMAP
function onCanvasResize() {{
  // Hidden (another view is open): keep the last real size.
  if (!graphEl.clientWidth || !graphEl.clientHeight) return;
  width = graphEl.clientWidth;
  height = graphEl.clientHeight;
  updateMinimapViewport();
  if (!fitWhenShown && !minimapWhenShown) return;
  // A pane that slides open passes through many sizes; use the last one.
  clearTimeout(shownTimer);
  shownTimer = setTimeout(() => {{
    minimapWhenShown = false;
    if (fitWhenShown) {{
      fitWhenShown = false;
      fitToScreen();
      setTimeout(updateMinimap, 800);
    }} else {{
      updateMinimap();
    }}
  }}, 300);
}}
new ResizeObserver(onCanvasResize).observe(graphEl);

// Fit to screen after simulation settles (once shown, if hidden right now)
setTimeout(() => {{
  fitWhenShown = true;
  onCanvasResize();
}}, 3000);
</script>
</body>
</html>"""
