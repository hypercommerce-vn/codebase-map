# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Git diff integration — detect changed files and compute impact zone.

Usage:
    codebase-map diff HEAD~1
    codebase-map diff HEAD~3 --depth 2
    codebase-map diff abc1234..def5678
"""

from __future__ import annotations

import json
import subprocess
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from codebase_map.graph.builder import GraphBuilder
from codebase_map.graph.models import Graph, Node

# HC-AI | ticket: FDD-TOOL-CODEMAP
# What export_html writes: the page title, then the graph data
_MAP_TITLE = "<title>Codebase Map — "
_MAP_DATA = '\nconst DATA = {"project": '
# Where a graph file is written, two folders below the project
_GRAPH_DIRS = (("docs", "function-map"), (".codebase-map-cache", "snapshots"))


@dataclass
class DiffResult:
    """Result of a git diff analysis on the codebase graph."""

    ref: str
    changed_files: list[str] = field(default_factory=list)
    changed_nodes: list[Node] = field(default_factory=list)
    impacted_nodes: list[Node] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to JSON-compatible dict."""
        return {
            "ref": self.ref,
            "changed_files": self.changed_files,
            "changed_nodes": [
                {
                    "id": n.id,
                    "name": n.name,
                    "type": n.node_type.value,
                    "layer": n.layer.value,
                    "domain": n.module_domain,
                    "file": n.file_path,
                    "line_start": n.line_start,
                }
                for n in self.changed_nodes
            ],
            "impacted_nodes": [
                {
                    "id": n.id,
                    "name": n.name,
                    "type": n.node_type.value,
                    "layer": n.layer.value,
                    "domain": n.module_domain,
                    "file": n.file_path,
                    "line_start": n.line_start,
                }
                for n in self.impacted_nodes
            ],
            "stats": self.stats,
        }

    def to_json(self, indent: int = 2) -> str:
        """Serialize to JSON string."""
        return json.dumps(self.to_dict(), indent=indent)

    def to_text(self) -> str:
        """Human-readable text output for CLI."""
        lines: list[str] = []
        lines.append(f"=== Git Diff Analysis: {self.ref} ===")
        lines.append("")

        # Changed files
        lines.append(f"Changed Files ({len(self.changed_files)}):")
        for f in self.changed_files:
            lines.append(f"  M {f}")
        lines.append("")

        # Changed nodes
        lines.append(f"Changed Nodes ({len(self.changed_nodes)}):")
        for node in self.changed_nodes:
            ntype = node.node_type.value
            layer = node.layer.value
            lines.append(
                f"  * {node.name:30s} {ntype:12s} {layer:12s} {node.file_path}"
            )
        lines.append("")

        # Impact zone
        lines.append(f"Impact Zone ({len(self.impacted_nodes)} " f"affected nodes):")
        for node in self.impacted_nodes:
            ntype = node.node_type.value
            domain = node.module_domain
            lines.append(
                f"  !! {node.name:30s} {ntype:12s} {domain:15s} {node.file_path}"
            )
        lines.append("")

        # Summary
        total = len(self.changed_nodes) + len(self.impacted_nodes)
        lines.append("--- Summary ---")
        lines.append(f"  Files changed:  {len(self.changed_files)}")
        lines.append(f"  Nodes changed:  {len(self.changed_nodes)}")
        lines.append(f"  Nodes impacted: {len(self.impacted_nodes)}")
        lines.append(f"  Total affected: {total}")

        if self.stats:
            lines.append("")
            lines.append("  By domain:")
            for domain, count in sorted(self.stats.items()):
                lines.append(f"    {domain}: {count}")

        return "\n".join(lines)


# HC-AI | ticket: FDD-TOOL-CODEMAP
class DiffAnalyzer:
    """Analyze git diff and map changed files to graph nodes + impact zone."""

    def __init__(
        self,
        graph: Graph,
        project_root: Path | None = None,
        graph_path: Path | None = None,
    ) -> None:
        """Git runs in ``project_root``.

        Pass ``graph_path``, the file the graph was read from, when the graph
        may belong to another folder of the repository (see ``_graph_root``).
        """
        self.graph = graph
        self.project_root = project_root or Path.cwd()
        self.graph_path = graph_path

    def analyze(self, ref: str = "HEAD~1", depth: int = 3) -> DiffResult:
        """Run full diff analysis: git diff → changed nodes → impact zone.

        Args:
            ref: Git ref to diff against (e.g. HEAD~1, abc..def, main)
            depth: How deep to trace impact (default 3 hops)

        Returns:
            DiffResult with changed files, nodes, and impacted nodes
        """
        # Step 1: Get changed files from git
        changed_files = self._git_changed_files(ref)

        # Step 2: Map changed files → graph nodes
        changed_nodes = self._map_files_to_nodes(changed_files)

        # Step 3: Compute impact zone for all changed nodes
        impacted_nodes = self._compute_impact(changed_nodes, depth)

        # Step 4: Compute stats by domain
        stats = self._compute_domain_stats(changed_nodes, impacted_nodes)

        return DiffResult(
            ref=ref,
            changed_files=changed_files,
            changed_nodes=changed_nodes,
            impacted_nodes=impacted_nodes,
            stats=stats,
        )

    def _git_changed_files(self, ref: str) -> list[str]:
        """Get list of changed source files from git diff.

        Source files are those of the languages the graph covers, see
        ``_source_extensions``. Deleted files are not listed.

        Supports formats:
            - HEAD~1 (compare with N commits ago)
            - abc1234..def5678 (compare two commits)
            - main (compare with branch)
            - HEAD~1 --staged (compare staged changes)
        """
        # -z: without it git quotes and escapes names that are not plain ASCII,
        # and "b\303\241n-h\303\240ng.html" matches no file of the graph.
        # diff.relative: a user setting that shortens the names in a subfolder.
        names = ["-c", "diff.relative=false"]
        names += ["diff", "--name-only", "-z", "--diff-filter=ACMR"]
        try:
            result = self._git(*names, ref)
            if result.returncode != 0:
                # Try as a range (e.g., main..HEAD)
                if ".." not in ref:
                    result = self._git(*names, f"{ref}..HEAD")
                if result.returncode != 0:
                    print(f"[WARN] git diff failed: {result.stderr.strip()}")
                    return []

            extensions = self._source_extensions()
            files = [f for f in result.stdout.split("\0") if f.endswith(extensions)]
            top = self._repository_top()
            return sorted(f for f in files if not _is_exported_map(top / f))

        except FileNotFoundError:
            print("[ERROR] git not found in PATH")
            return []
        except subprocess.TimeoutExpired:
            print("[ERROR] git diff timed out")
            return []

    def _git(self, *args: str) -> subprocess.CompletedProcess[str]:
        """Run git in the project root. Git writes file names as UTF-8."""
        return subprocess.run(
            ["git", *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(self.project_root),
            timeout=30,
        )

    def _repository_top(self) -> Path:
        """The folder git's file names start from."""
        top = self._git("rev-parse", "--show-toplevel").stdout.rstrip("\n")
        return Path(top).resolve()

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def _graph_files(self) -> set[str]:
        """Files the graph was built from, relative to the project root.

        The metadata also names files without any function; graphs written
        before VIBE-102 do not have it.
        """
        files = {_normalize(node.file_path) for node in self.graph.nodes.values()}
        files.update(_normalize(f) for f in self.graph.metadata.get("files") or ())
        files.discard("")
        return files

    def _source_extensions(self) -> tuple[str, ...]:
        """Extensions of the languages this graph covers.

        All the extensions of a language count, not only those seen in the
        graph, so a file added after the graph was made is still listed. Other
        languages are left out: the HTML docs of a Python project are not part
        of its map.
        """
        seen = {PurePosixPath(f).suffix for f in self._graph_files()} - {""}
        languages = [
            set(parser().supported_extensions())
            for parser in GraphBuilder.PARSERS.values()
        ]
        covered = [extensions for extensions in languages if extensions & seen]
        return tuple(seen.union(*(covered or languages)))

    def _map_files_to_nodes(self, changed_files: list[str]) -> list[Node]:
        """Map changed file paths to graph nodes in those files.

        Python keeps the tolerant comparison of ``_paths_match``. The names of
        other files repeat from folder to folder (index.html, index.ts,
        page.tsx), where that would report files nobody touched, so they are
        compared by their real location on disk.
        """
        if not changed_files:
            return []
        python_files = [_normalize(f) for f in changed_files if f.endswith(".py")]
        top = self._repository_top()
        changed = {_normalize(str(top / f)) for f in changed_files}
        root = self._graph_root(top)

        def is_changed(path: str) -> bool:
            if path.endswith(".py"):
                return any(self._paths_match(path, f) for f in python_files)
            # resolve: a source folder may be "../shared" or a symbolic link.
            # The plain path too: git lists a link that points elsewhere now.
            file = root / path
            return any(_normalize(str(p)) in changed for p in (file, file.resolve()))

        paths = {node.file_path for node in self.graph.nodes.values()}
        matched = {path for path in paths if path and is_changed(_normalize(path))}
        changed_nodes = [n for n in self.graph.nodes.values() if n.file_path in matched]
        return sorted(changed_nodes, key=lambda n: (n.file_path, n.line_start))

    def _graph_root(self, top: Path) -> Path:
        """The folder the graph's file names start from.

        Usually the project root. ``diff`` may also run in another folder of
        the repository (``-f web/docs/function-map/graph.json``); the project
        is then a folder above the graph file: the one that has its files.
        When several have them all, as with an index.html in each, the place
        ``generate`` writes the graph to decides.
        """
        roots = [self.project_root.resolve()]
        if self.graph_path is not None:
            graph_file = self.graph_path.resolve()
            if graph_file.parts[-3:-1] in _GRAPH_DIRS:
                roots.insert(0, graph_file.parents[2])
            roots.extend(graph_file.parents)
            roots = [r for r in roots if r == top or top in r.parents]
        files = self._graph_files()
        return max(roots, key=lambda root: sum((root / f).exists() for f in files))

    def _paths_match(self, node_path: str, diff_path: str) -> bool:
        """Check if a node's file_path matches a git diff path.

        Handles cases where paths might have different prefixes.
        """
        # Exact match
        if node_path == diff_path:
            return True
        # One ends with the other
        if node_path.endswith(diff_path) or diff_path.endswith(node_path):
            return True
        # Strip common prefixes and compare filenames
        node_parts = Path(node_path).parts
        diff_parts = Path(diff_path).parts
        # Compare from the end (at least filename + parent dir)
        min_parts = min(len(node_parts), len(diff_parts), 2)
        if min_parts > 0:
            return node_parts[-min_parts:] == diff_parts[-min_parts:]
        return False

    def _compute_impact(self, changed_nodes: list[Node], depth: int) -> list[Node]:
        """Compute impact zone: all nodes affected by changes.

        Uses the graph's built-in impact_analysis (BFS on dependents).
        Excludes the changed nodes themselves from the result.
        """
        changed_ids = {n.id for n in changed_nodes}
        impacted_ids: set[str] = set()

        for node in changed_nodes:
            affected = self.graph.impact_analysis(node.id, depth=depth)
            impacted_ids.update(affected)

        # Remove changed nodes from impact (they are already "changed")
        impacted_ids -= changed_ids

        # Resolve IDs to Node objects
        impacted_nodes: list[Node] = []
        for nid in impacted_ids:
            node = self.graph.get_node(nid)
            if node:
                impacted_nodes.append(node)

        return sorted(impacted_nodes, key=lambda n: (n.module_domain, n.name))

    def _compute_domain_stats(
        self,
        changed_nodes: list[Node],
        impacted_nodes: list[Node],
    ) -> dict[str, int]:
        """Count affected nodes per domain."""
        domain_counts: dict[str, int] = {}
        all_nodes = changed_nodes + impacted_nodes
        for node in all_nodes:
            domain = node.module_domain
            domain_counts[domain] = domain_counts.get(domain, 0) + 1
        return domain_counts


# HC-AI | ticket: FDD-TOOL-CODEMAP
def _normalize(path: str) -> str:
    """One spelling per path, to compare git's names with the graph's.

    Windows graphs have backslashes. macOS may store "à" as "a" + accent (NFD)
    where git reports the single character (NFC).
    """
    return unicodedata.normalize("NFC", path.replace("\\", "/"))


def _is_exported_map(path: Path) -> bool:
    """True for the HTML map: each ``generate`` rewrites it, nobody edited it.

    Told by its content. A user's own index.html may sit next to graph.json.
    """
    if path.suffix != ".html":
        return False
    try:
        page = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return _MAP_TITLE in page and _MAP_DATA in page
