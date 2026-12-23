# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Git diff integration — detect changed files and compute impact zone.

Usage:
    codebase-map diff HEAD~1
    codebase-map diff HEAD~3 --depth 2
    codebase-map diff abc1234..def5678
"""

from __future__ import annotations

import json
import os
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

        ``graph_path`` is the file the graph was read from. It helps to find
        the files of a graph that does not say where they are.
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
        """The folder git's file names start from.

        Asked for as a relative path ("../../"): some builds of git for
        Windows write absolute ones in a form Python does not read.
        """
        up = self._git("rev-parse", "--show-cdup").stdout.rstrip("\n")
        return (self.project_root.resolve() / up).resolve()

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

        Files are compared by their location on disk. Names alone repeat from
        folder to folder (index.html, page.tsx, core/utils.py) and end alike
        (my_utils.py, utils.py).
        """
        if not changed_files:
            return []
        top = self._repository_top()
        names = [_normalize(f) for f in changed_files]
        changed = {_normalize(str(top / f)) for f in changed_files}
        roots = self._graph_roots(top)

        def is_changed(path: str) -> bool:
            if not roots:
                # Nothing to go by: whole folder and file names from the end
                return any(
                    f"/{name}".endswith(f"/{path}") or f"/{path}".endswith(f"/{name}")
                    for name in names
                )
            # resolve: a source folder may be "../shared" or a symbolic link.
            # The plain path too: git lists a link that points elsewhere now.
            files = [root / path for root in roots]
            files += [file.resolve() for file in files]
            return any(_normalize(str(file)) in changed for file in files)

        paths = {node.file_path for node in self.graph.nodes.values()}
        matched = {path for path in paths if path and is_changed(_normalize(path))}
        changed_nodes = [n for n in self.graph.nodes.values() if n.file_path in matched]
        return sorted(changed_nodes, key=lambda n: (n.file_path, n.line_start))

    def _graph_roots(self, top: Path) -> list[Path]:
        """The folder the graph's file names start from, where that is known.

        ``generate`` records it. Without a record that fits (a graph made
        before that, or for a folder that holds several repositories) every
        folder that has a file of the graph is returned: a function reported
        once too often is better than a changed one left out. Empty when there
        is none.
        """
        files = self._graph_files()
        inside = os.path.join(top, "")

        def found(root: Path) -> int:
            """How many files of the graph the repository has below root."""
            paths = (os.path.normpath(os.path.join(root, f)) for f in files)
            return sum(p.startswith(inside) and os.path.exists(p) for p in paths)

        roots = [self.project_root.resolve()]
        if self.graph_path is not None:
            roots.extend(self.graph_path.resolve().parents)
        recorded = self.graph.metadata.get("project_dir")
        if isinstance(recorded, str):
            project = top / recorded
            # Fewer than half: the record is about a repository around this one
            if found(project) * 2 >= len(files):
                return [project]
            roots.append(project)
        return [root for root in dict.fromkeys(roots) if found(root)]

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
