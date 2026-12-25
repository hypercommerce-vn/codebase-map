# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Graph Builder — orchestrates parsers and builds the complete graph."""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import posixpath
import re
import subprocess
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from codebase_map import __version__
from codebase_map.config import Config, SourceConfig
from codebase_map.fingerprint import HASH_LENGTH, module_level_hash
from codebase_map.graph.cache import BuildCache, CacheStats
from codebase_map.graph.mentions import (
    MAX_PLACES,
    NO_SCRIPTS,
    SourceText,
    find_mentions,
    find_unread,
    open_files,
)
from codebase_map.graph.models import Edge, EdgeType, Graph, Node, NodeType
from codebase_map.graph.python_names import PythonNames
from codebase_map.parsers.absence import OwnMethods, loaded_in
from codebase_map.parsers.base import BaseParser, decode_source
from codebase_map.parsers.html_parser import (
    HTML_EXTENSIONS,
    HtmlParser,
    is_codebase_map_export,
    split_page,
)
from codebase_map.parsers.late_loads import files_named, words_for
from codebase_map.parsers.python_parser import PythonParser
from codebase_map.parsers.typescript_parser import WHOLE, TypeScriptParser
from codebase_map.parsers.wrapped_values import STATED

logger = logging.getLogger(__name__)


class GraphBuilder:
    """Build a complete function dependency graph from config."""

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # CM-S3-06: Register TypeScript parser alongside Python
    PARSERS: dict[str, type[BaseParser]] = {
        "python": PythonParser,
        "typescript": TypeScriptParser,
        "javascript": TypeScriptParser,
        "html": HtmlParser,
    }

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # CBM-P1-01/02: Accept optional label for snapshot metadata
    def __init__(self, config: Config, use_cache: bool = True, label: str = "") -> None:
        self.config = config
        self.use_cache = use_cache
        self._label = label
        self.graph = Graph(
            project=config.project,
            generated_at=datetime.now(timezone.utc).isoformat(),
        )
        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # CM-S2-02: Incremental cache setup
        self._cache = BuildCache(cache_dir=config.project_root if use_cache else None)
        self._cache_stats = CacheStats()
        self._all_files: set[str] = set()
        # VIBE-102: {posix path: {"hash": ..., "module_hash": ...}} per source file
        self._files: dict[str, dict[str, Any]] = {}
        # VIBE-103: {module id: posix path} of the Python files, to resolve imports
        self._python_modules: dict[str, str] = {}
        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # STACK-102: what is needed to find uses that have no edge, by posix path
        self._texts: dict[str, SourceText] = {}
        self._failures: dict[str, str] = {}  # files a parser could not read
        self._ts_names: _TsNames | None = None
        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # STACK-103: (posix path, edge) of the names Python files hand on, and one
        # record per file of what its names stand for. They are not in the graph.
        self._values: list[tuple[str, Edge]] = []
        # The same for the objects of scripts and the functions they have
        self._objects: list[tuple[str, dict[str, Any]]] = []
        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # (posix path, note) of the variables that a wrapper makes
        self._wrapped: list[tuple[str, dict[str, Any]]] = []
        # (file, the file it loads late, the function it takes of that)
        self._late: list[tuple[str, str, str]] = []
        # (function or file, name) where each call of that name got an edge
        self._settled: set[tuple[str, str]] = set()
        self._shared_ids: set[str] = set()  # module ids that several files have
        # Every text with JavaScript in it, or None if one could not be read
        self._scripts: list[SourceText] | None = None
        # what ``find_unread`` says
        self._unread: tuple[dict[str, Any], list[SourceText], set[str]]

    @property
    def cache_stats(self) -> CacheStats:
        """Get cache statistics from the last build."""
        return self._cache_stats

    def build(self) -> Graph:
        """Parse all sources and build the graph."""
        start_time = time.monotonic()

        # Load existing cache
        if self.use_cache:
            self._cache.load(project=self.config.project)

        for source in self.config.sources:
            self._process_source(source)

        # Remove stale cache entries (deleted files)
        if self.use_cache:
            removed = self._cache.remove_stale(self._all_files)
            self._cache_stats.removed_files = removed

        self._resolve_self_references()
        self._resolve_typescript_calls()
        self._link_object_calls()
        self._resolve_python_calls()
        self._unread = find_unread(self.config, self._files, self._failures)
        self._scripts = self._all_scripts()
        self._link_python_values()
        self._link_script_values()
        self._resolve_file_imports()
        self._collect_module_level_calls()
        self._deduplicate_edges()
        unread, mentions = self._collect_unknowns()
        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # CM-S3-04: Apply YAML-defined business flow patterns
        self._apply_flow_patterns()
        # CM-S4-01: Apply YAML-defined domain overrides (after flows, before save)
        self._apply_domain_overrides()

        # Save updated cache
        if self.use_cache:
            self._cache.save()

        # Compute cache stats
        total = self._cache_stats.total_files
        if total > 0:
            self._cache_stats.cache_hit_rate = (
                self._cache_stats.cached_files / total * 100
            )

        elapsed = time.monotonic() - start_time

        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # CBM-P1-01: Build full snapshot metadata (v2.1 schema)
        git_info = _collect_git_info(self.config.project_root)
        label = self._label or _auto_label(git_info)
        graph_stats = self.graph.stats()

        self.graph.metadata = {
            "version": "2.1",
            "generated_at": self.graph.generated_at,
            "commit_sha": git_info.get("commit_sha", ""),
            "branch": git_info.get("branch", ""),
            "label": label,
            "generator_version": __version__,
            "source_paths": [s.path for s in self.config.sources],
            "stats": {
                "total_functions": graph_stats["total_nodes"],
                "total_files": self._cache_stats.total_files,
                "total_edges": graph_stats["total_edges"],
            },
            "build_time_ms": round(elapsed * 1000),
            "cache_stats": {
                "total_files": self._cache_stats.total_files,
                "cached": self._cache_stats.cached_files,
                "parsed": self._cache_stats.parsed_files,
                "removed": self._cache_stats.removed_files,
                "hit_rate": round(self._cache_stats.cache_hit_rate, 1),
            },
            # VIBE-102: content fingerprints, compared by `snapshot-diff`
            "files": dict(sorted(self._files.items())),
            # STACK-102: what the graph does not cover, used by `impact`
            "unread": unread,
            "mentions": mentions,
        }

        return self.graph

    def _process_source(self, source: SourceConfig) -> None:
        """Process a single source configuration."""
        parser_cls = self.PARSERS.get(source.language)
        if not parser_cls:
            print(f"[WARN] No parser for language: {source.language}")
            return

        parser = parser_cls()
        source_path = self.config.project_root / source.path

        if not source_path.exists():
            print(f"[WARN] Source path not found: {source_path}")
            return

        extensions = parser.supported_extensions()
        files = self._collect_files(
            source_path, extensions, source.exclude, source.exclude_dirs
        )
        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # The map this tool wrote on the last run is not project code
        files = [f for f in files if not is_codebase_map_export(f)]

        for file_path in sorted(files):
            rel = file_path.relative_to(self.config.project_root)
            rel_path = str(rel)
            self._all_files.add(rel_path)
            self._cache_stats.total_files += 1
            if rel.suffix == ".py":
                module = parser.module_id(rel, source.base_module)
                path = self._python_modules.setdefault(module, rel.as_posix())
                if path != rel.as_posix():
                    self._shared_ids.add(module)

            # HC-AI | ticket: FDD-TOOL-CODEMAP
            # VIBE-102: read each file once. The hash drives the cache and is
            # stored in the snapshot so two snapshots can be compared by content.
            # The hash is empty when the file could not be opened (STACK-102).
            file_hash, lines = _read_source(file_path)

            # CM-S2-02: Check cache before parsing
            cache_key = f"{_PARSE_REVISION}:{file_hash}"
            if self.use_cache and not self._cache.is_changed(rel_path, cache_key):
                cached = self._cache.get_cached(rel_path)
                if cached is not None:
                    cached_nodes, cached_edges = cached
                    for node in cached_nodes:
                        self._add_node(node)
                    self._add_edges(rel, cached_edges)
                    self._cache_stats.cached_files += 1
                    self._record_file(rel, file_hash, lines, cached_nodes, parser)
                    continue

            # Cache miss or no cache — parse file. The project-relative path is
            # passed so node ids do not depend on where the project sits on disk.
            nodes, edges = parser.parse_file(file_path, source.base_module, rel)
            if parser.failure:
                self._failures[rel.as_posix()] = parser.failure

            for node in nodes:
                # Override file_path to be relative
                node.file_path = rel_path
                self._add_node(node)

            self._add_edges(rel, edges)

            # Update cache with fresh parse results. A file that failed is not
            # cached, or the next build would take it for an empty one.
            if self.use_cache and not parser.failure:
                # Nodes already have rel_path set
                self._cache.update(rel_path, cache_key, nodes, edges)

            self._cache_stats.parsed_files += 1
            self._record_file(rel, file_hash, lines, nodes, parser)

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # `card.js` and `card.tsx` give the same ids. The node of a wrapped value takes
    # the place of no other one.
    def _add_node(self, node: Node) -> bool:
        there = self.graph.nodes.get(node.id)
        if "wrapped" in node.metadata and there and "wrapped" not in there.metadata:
            return False
        self.graph.add_node(node)
        return True

    def _add_edges(self, rel: Path, edges: list[Edge]) -> None:
        for edge in edges:
            via = edge.metadata.get("via")
            if via == "objects":
                self._objects.append((rel.as_posix(), edge.metadata))
            elif via == "wrapped":
                path = rel.as_posix()
                self._wrapped += [(path, note) for note in edge.metadata["values"]]
            elif via in ("value", "names") and rel.suffix == _PY_EXTENSION:
                self._values.append((rel.as_posix(), edge))
            else:
                self.graph.add_edge(edge)

    def _record_file(
        self,
        rel: Path,
        file_hash: str,
        lines: list[str],
        nodes: list[Node],
        parser: BaseParser,
    ) -> None:
        """Remember the file's fingerprints for the snapshot metadata.

        ``module_hash`` covers the code outside functions that runs: constants
        and top-level statements. Imports and type declarations are left out
        (VIBE-103) — an import is recorded as a dependency instead, and a type
        cannot change behaviour. So is not the call of a wrapper: it runs with the
        file, and may run the function that it gets.
        """
        covered = [
            (n.line_start, n.line_end or n.line_start)
            for n in nodes
            if "wrapped" not in n.metadata
        ]
        covered.extend(parser.non_runtime_ranges(lines))
        self._files[rel.as_posix()] = {
            "hash": file_hash[:HASH_LENGTH],
            "module_hash": module_level_hash(lines, covered, parser.indent_matters),
        }
        self._texts[rel.as_posix()] = SourceText(rel.as_posix(), "\n".join(lines))

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # VIBE-101: walk with directory pruning instead of rglob-then-filter, so a
    # project with a large node_modules/ is not traversed file by file.
    def _collect_files(
        self,
        root: Path,
        extensions: list[str],
        excludes: list[str],
        exclude_dirs: list[str] | None = None,
    ) -> list[Path]:
        """Collect all files matching extensions, respecting excludes.

        ``excludes`` are substrings of the path relative to ``root``.
        ``exclude_dirs`` are directory names matched as whole path segments.
        """
        suffixes = tuple(extensions)
        skip_dirs = set(exclude_dirs or ())
        files: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(root):
            # A directory whose name contains an exclude substring can only
            # hold excluded files, so skipping it does not change the result.
            dirnames[:] = [
                d
                for d in dirnames
                if d not in skip_dirs and not any(exc in d for exc in excludes)
            ]
            for filename in filenames:
                if not filename.endswith(suffixes):
                    continue
                file_path = Path(dirpath) / filename
                rel = str(file_path.relative_to(root))
                if any(exc in rel for exc in excludes):
                    continue
                files.append(file_path)
        return files

    def _resolve_self_references(self) -> None:
        """Resolve self.method() calls to actual class method nodes."""
        for edge in self.graph.edges:
            if edge.target.startswith("self."):
                method_name = edge.target.split("self.", 1)[1]
                # Find the caller's parent class
                caller = self.graph.get_node(edge.source)
                if caller and caller.parent_class:
                    resolved = f"{caller.parent_class}.{method_name}"
                    if resolved in self.graph.nodes:
                        edge.target = resolved

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # VIBE-102: the TypeScript/JavaScript parser records calls as bare names.
    # Point each one at the function it refers to — through the caller's
    # imports, or a function of the same file — so impact analysis works for
    # these languages. Calls to built-ins and packages keep their bare name.
    def _resolve_typescript_calls(self) -> None:
        resolver = self._ts_resolver()
        if not resolver and not self._wrapped:
            return

        names = _TsNames(self.graph, resolver, self._objects)
        if resolver:
            self._ts_names = names
        self._link_wrapped(names)
        more: list[Edge] = []
        for edge in self.graph.edges:
            if edge.edge_type not in (EdgeType.CALLS, EdgeType.INHERITS):
                continue
            if edge.target in self.graph.nodes:
                continue
            path = edge.metadata.get("module_level", "")
            if not path:
                caller = self.graph.nodes.get(edge.source)
                if caller is None or caller.metadata.get("language") != "typescript":
                    continue
                path = _posix(caller.file_path)
            elif path.endswith(_PY_EXTENSION):
                continue
            resolved = names.resolve(path, edge.target)
            hidden = "hidden" in edge.metadata
            made = None if hidden else names.made(path, edge.target)
            # The file is no user of all that its wrapped values use: this would
            # explain `register(Card)` next to `const Page = memo(() => <Card />)`
            if made and edge.metadata.get("in_wrapped") in self.graph.nodes:
                edge.metadata["has_twin"] = True  # the edge of the wrapped value
                made = None
            if resolved and names.is_exported(made):
                metadata = dict(edge.metadata)
                more.append(Edge(edge.source, made, edge.edge_type, metadata))
            if resolved or made:
                edge.target = resolved or made
        self.graph.edges += more

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # `const Card = memo(Base)` is a function when `Base` is one, and that may be in
    # another file or be made by a wrapper as well. A function the wrapper gets is
    # used by the variable (``via`` "value"). The place stays one that ``impact``
    # reports, for the wrapper may hand it on to something else too.
    def _link_wrapped(self, names: "_TsNames") -> None:
        nodes = self.graph.nodes
        maybe: dict[str, tuple[Node, dict[str, Any]]] = {}
        tried: list[Node] = []
        for path, note in self._wrapped:
            if "node" in note and note["id"] not in nodes:
                part = Graph.from_dict({"nodes": [copy.deepcopy(note["node"])]})
                for node in part.nodes.values():
                    node.file_path = path
                    maybe[node.id] = node, note
                    names.add_made(node)
                    tried.append(node)
        uses: list[tuple[str, str]] = []
        open_ones: list[tuple[str, str]] = []
        late: list[tuple[str, tuple[str, str, str]]] = []
        for path, note in self._wrapped:
            node = nodes.get(note["id"]) or maybe.get(note["id"], (None,))[0]
            if node is None or _posix(node.file_path) != path:
                continue
            found = [
                what if kind == "own" else names.surely(path, what)
                for kind, what in note["uses"]
            ]
            for source, taken, by in note["loads"]:
                target = names.resolver.resolve(source, path) if taken else None
                function = names.exported(target, taken) if target else None
                found.append(function)
                if target and function and names.is_library(path, by):
                    late.append((node.id, (path, target, function)))
            uses += [(node.id, target) for target in found if target]
            if None in found:
                open_ones.append((path, node.id))
        # From the functions there are to all that is made of them
        users: dict[str, list[str]] = {}
        for user, target in uses:
            users.setdefault(target, []).append(user)
        certain = [target for target in users if target in nodes]
        for target in certain:  # grows while it is read
            for user in users.get(target, ()):
                if user not in nodes:
                    node, note = maybe.pop(user)
                    nodes[user] = node
                    certain.append(user)
                    for name, metadata in note.get("calls", ()):
                        self.graph.add_edge(
                            Edge(user, name, EdgeType.CALLS, dict(metadata))
                        )
        self._late = [load for user, load in late if user in nodes and load[2] in nodes]
        for node in tried:
            if nodes.get(node.id) is not node:
                names.drop_made(node)
        for user, target in uses:
            if user != target and user in nodes and target in nodes:
                self.graph.add_edge(
                    Edge(user, target, EdgeType.CALLS, dict(_HANDED_ON))
                )
        # `const Page = lazy(() => import("@ui/page"))`, which CBM did not find: the
        # function in there can be called `Page` too, and `<Page />` is its use
        for path, user in open_ones:
            if user in nodes:
                node = nodes[user]
                self._texts[path].open.add((node.name, node.line_start))

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # `api.save()` runs the `save` of the object or the module `api`, where the
    # parser is sure which one that is; see ``_KnownObjects.find``.
    # These edges only add to the others: `save` may have been replaced in a way
    # that CBM does not see, by the function which the name alone leads to.
    def _link_object_calls(self) -> None:
        nodes = self.graph.nodes
        names = self._ts_names
        calls = [e for e in self.graph.edges if e.edge_type is EdgeType.CALLS]
        known = {(edge.source, edge.target) for edge in calls}
        open_calls = Counter(
            (edge.metadata.get("module_level") or edge.source, edge.target)
            for edge in calls
            if edge.target not in nodes
        )
        listed: list[tuple[str, str, str]] = []
        for path, note in self._objects:
            for source, in_module, kind, what, name in note["calls"]:
                module_file = path if in_module else ""
                if not in_module and source not in nodes:
                    continue  # what seemed to be made of a function is not
                found: str | None = what
                if kind == "import":
                    found = names.method(path, what, name) if names else None
                elif kind == "listed" and names:
                    found = names.resolve(path, what) or names.made(path, what)
                node = nodes.get(found or "")
                if node is None:
                    continue
                if in_module in nodes and "wrapped" in node.metadata:
                    continue  # as in ``_resolve_typescript_calls``
                if kind == "own" and _posix(node.file_path) != path:
                    continue  # another file has a function with the same id
                if node.name != name:
                    listed.append((source, node.id, module_file))
                    continue
                open_calls[module_file or source, name] -= 1
                self._add_call(known, source, node.id, module_file)
        # `api.cancel()` runs `cancelBooking`, but it does not say that name. So like
        # any function that is handed on, this explains no place that has the name.
        for source, target, module_file in listed:
            if self._add_call(known, source, target, module_file, via="value"):
                if module_file:
                    self._texts[module_file].handed.add(nodes[target].name)
        self._settled = {key for key, count in open_calls.items() if count <= 0}

    def _add_call(
        self,
        known: set[tuple[str, str]],
        source: str,
        target: str,
        module_file: str,
        **metadata: str,
    ) -> bool:
        if (source, target) in known:
            return False
        known.add((source, target))
        if module_file:
            metadata["module_level"] = module_file
        self.graph.add_edge(Edge(source, target, EdgeType.CALLS, metadata))
        return True

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # VIBE-103: a Python call target is spelled the way the import spells it
    # (`app.services.create`), which is not the node id when the package sits
    # in a subfolder or a `src` layout (`backend.app.services.create`). Match
    # by the tail of the id when exactly one node ends that way.
    def _resolve_python_calls(self) -> None:
        tails: dict[str, str | None] = {}
        for node in self.graph.nodes.values():
            if not node.file_path.endswith(_PY_EXTENSION):
                continue
            parts = node.id.split(".")
            for start in range(1, len(parts) - 1):
                tail = ".".join(parts[start:])
                tails[tail] = node.id if tails.get(tail, node.id) == node.id else None
        if not tails:
            return
        for edge in self.graph.edges:
            if edge.edge_type is EdgeType.IMPORTS or edge.target in self.graph.nodes:
                continue
            origin = edge.metadata.get("module_level", "")
            if not origin:
                caller = self.graph.nodes.get(edge.source)
                origin = caller.file_path if caller else ""
            if not origin.endswith(_PY_EXTENSION):
                continue
            resolved = tails.get(edge.target)
            if resolved:
                edge.target = resolved

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # STACK-103: a function that is handed on (`Depends(get_db)`, `{"a": on_a}`) is
    # used by the code that does so, and a call to `load = cache(_load)` runs
    # `_load`. Only names that surely mean one function of the project are linked;
    # the others stay "mentions". So does a linked place, unless the function is used
    # right there: what gets it from a table or a variable is not looked for.
    def _link_python_values(self) -> None:
        values = [item for item in self._values if item[1].metadata["via"] == "value"]
        if not values:
            return
        names = PythonNames(
            self.graph,
            self._python_modules,
            self._shared_ids,
            self._values,
            self._texts,
            self._unread,
        )
        nodes = self.graph.nodes
        known: set[tuple[str, str]] = set()
        kept: list[Edge] = []
        through: list[Edge] = []
        for edge in self.graph.edges:
            if edge.edge_type is EdgeType.IMPORTS or edge.target in nodes:
                kept.append(edge)
                if edge.edge_type is not EdgeType.IMPORTS:
                    known.add((edge.source, edge.target))
            elif edge.target.rpartition(".")[2] in names.given:
                through.append(edge)
            else:
                kept.append(edge)
        for edge in through:
            path = edge.metadata.get("module_level", "")
            caller = nodes.get(edge.source)
            if caller and not path:
                path = _posix(caller.file_path)
            target = names.called(path, edge, caller)
            if target:
                edge.target, edge.edge_type = target, EdgeType.CALLS
                edge.metadata = {**edge.metadata, "via": "value"}
                if (edge.source, target) in known:
                    continue
                known.add((edge.source, target))
                if edge.metadata.get("module_level"):
                    self._texts[path].handed.add(nodes[target].name)
            kept.append(edge)
        for path, edge in values:
            info = edge.metadata
            target = names.find(edge.target, path, *info["is"])
            if not target or not (info.get("module") or edge.source in nodes):
                continue
            text = self._texts[path]
            for line, column, word, user in info["at"]:
                text.linked.add((line, column, word))
                if names.keeps(user):
                    text.open.add((nodes[target].name, line))
            if edge.source == target or (edge.source, target) in known:
                continue
            known.add((edge.source, target))
            metadata = {"via": "value"}
            if info.get("module"):
                metadata["module_level"] = path
                text.handed.add(nodes[target].name)
            kept.append(Edge(edge.source, target, EdgeType.CALLS, metadata))
        self.graph.edges = kept

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    def _all_scripts(self) -> list[SourceText] | None:
        """The text of all that can have a script in it, or None if some has no text."""
        texts = [*self._texts.values(), *self._unread[1]]
        searched = {text.path for text in texts}
        for path in self._unread[0]:
            if path not in searched and not path.endswith(NO_SCRIPTS):
                return None
        return [text for text in texts if not text.path.endswith(NO_SCRIPTS)]

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # The same for scripts: `rows.map(save)`, `useQuery({ queryFn: api.load })`.
    # Whoever names a function uses it, but where it goes from there is not looked
    # for. So ``impact`` still reports the place, except where the page or a method
    # of the language runs the function right there.
    def _link_script_values(self) -> None:
        names = self._ts_names
        nodes = self.graph.nodes
        own = OwnMethods(self._scripts and [text.text for text in self._scripts])
        known = {
            (edge.metadata.get("module_level") or edge.source, edge.target)
            for edge in self.graph.edges
            if edge.edge_type is not EdgeType.IMPORTS
        }
        for path, note in self._objects:
            for source, owner, in_module, *item in note["values"]:
                kind, what, name, runs, line, column = item
                if owner in nodes and "wrapped" in nodes[owner].metadata:
                    source, in_module = owner, False
                if not (in_module or source in nodes):
                    continue
                targets = self._value_targets(path, kind, what, name)
                for target in targets:
                    user = path if in_module else source
                    if source == target or (user, target) in known:
                        continue
                    known.add((user, target))
                    metadata = dict(_HANDED_ON)
                    if in_module:
                        metadata["module_level"] = path
                    edge = Edge(source, target, EdgeType.CALLS, metadata)
                    self.graph.add_edge(edge)
                if len(targets) != 1 or not runs or runs in own:
                    continue
                if kind == "own" or names.is_only(path, what, targets[0]):
                    self._texts[path].linked.add((line, column, name))

    def _value_targets(self, path: str, kind: str, what: str, name: str) -> list[str]:
        """The functions that a name stands for: none, one, or one and a wrapped one."""
        names = self._ts_names
        found: list[str | None] = [what]
        if kind != "own" and names is None:
            return []
        if kind == "name":  # as in ``_resolve_typescript_calls``
            made = names.made(path, what)
            found = [names.resolve(path, what) or made]
            found += [made] if names.is_exported(made) else []
        elif kind == "import":
            found = [names.method(path, what, name)]
        elif kind == "listed":
            found = [names.resolve(path, what) or names.made(path, what)]
        result: list[str] = []
        for node_id in found:
            node = self.graph.nodes.get(node_id or "")
            if node is None or node.id in result:
                continue
            is_class = node.node_type is NodeType.CLASS or (
                node.node_type is NodeType.ROUTE and not node.parent_class
            )
            if is_class or (kind == "own" and _posix(node.file_path) != path):
                continue
            result.append(node.id)
        return result

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # VIBE-103: which project files each file imports at runtime. Stored per
    # file as ``imports`` in the snapshot metadata, so a change to a constant
    # in one file can be traced to the code that uses it. Type-only imports
    # are left out; packages and built-ins match no project file.
    def _resolve_file_imports(self) -> None:
        resolver = self._ts_resolver()
        imported: dict[str, set[str]] = {}
        importers: dict[str, list[tuple[str, str]]] = {}
        packages = {part for name in self._python_modules for part in name.split(".")}
        for edge in self.graph.edges:
            importer = edge.metadata.get("file")
            if edge.edge_type is not EdgeType.IMPORTS or not importer:
                continue
            if importer not in self._files or edge.metadata.get("type_only"):
                continue
            if importer.endswith(_PY_EXTENSION):
                target = self._python_import_file(edge.target, importer)
                self._note_python_module(edge, importer, target)
            else:
                target = resolver.resolve(edge.target, importer)
            if target and target != importer:
                imported.setdefault(importer, set()).add(target)
                how = _import_kind(edge)
                importers.setdefault(target, []).append((importer, how))
            elif target is None and edge.target.split(".")[0] not in packages:
                self._texts[importer].external.add(edge.target)
        for path, targets in imported.items():
            self._files[path]["imports"] = sorted(targets)
        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # STACK-102: files whose exports may be used by something CBM cannot see
        for path, reason in open_files(self._files, importers).items():
            self._files[path]["open"] = reason

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # VIBE-103: calls made by a file's top-level code — an inline route
    # handler, `export const POST = withAuth(...)`, `ITEMS = seed()` — have no
    # node to start from. They are stored per file as ``calls`` and leave the
    # edge list, so the graph still holds only node-to-node calls.
    def _collect_module_level_calls(self) -> None:
        kept: list[Edge] = []
        calls: dict[str, set[str]] = {}
        run: set[tuple[str, str]] = set()  # those that are not only handed on
        for edge in self.graph.edges:
            edge.metadata.pop("hidden", None)
            path = edge.metadata.get("module_level")
            if not path:
                kept.append(edge)
            elif edge.target in self.graph.nodes:
                calls.setdefault(path, set()).add(edge.target)
                if "handed" not in edge.metadata:
                    run.add((path, edge.target))
            elif "has_twin" in edge.metadata:
                continue
            elif path in self._texts and (path, edge.target) not in self._settled:
                # `presets.zero.make()`, or `make()` that is imported from a file
                # CBM did not find: STACK-102 must not take another call to a
                # function named `make` for this one
                self._texts[path].missed.add(edge.target.rpartition(".")[2])
        self.graph.edges = kept
        for path, targets in calls.items():
            if path in self._files:
                self._files[path]["calls"] = sorted(targets)
                handed = sorted(t for t in targets if (path, t) not in run)
                if handed:
                    self._files[path]["handed"] = handed

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # STACK-102: the parts of the project the graph says nothing about
    def _collect_unknowns(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """``(unread files, names used without an edge)`` for the metadata."""
        unread, others, _words = self._unread
        for path in self._failures:
            self._texts[path].parsed = False
        self._link_script_imports(others)
        self.graph.metadata["files"] = self._files  # calls of top-level code
        texts = sorted([*self._texts.values(), *others], key=lambda text: text.path)
        self._texts = {}
        mentions, values = find_mentions(self.graph, texts, self._settled)
        mentions = self._doubt_unused(mentions)
        self._mark_open(values, "used_as_value")
        return unread, mentions

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # `const stop = watch(() => save())`: nothing has to use `stop` for `save` to
    # run. The place where the wrapper gets the function is then the one to look at.
    def _doubt_unused(self, mentions: dict[str, Any]) -> dict[str, Any]:
        used = {
            edge.target
            for edge in self.graph.edges
            if edge.source != edge.target and "handed" not in edge.metadata
        }
        for info in self._files.values():
            used.update({*info.get("calls", ())} - {*info.get("handed", ())})
        added: dict[str, Any] = {}
        for node in self.graph.nodes.values():
            if "wrapped" not in node.metadata or node.id in used:
                continue
            path = _posix(node.file_path)
            if "exported" in node.metadata and self._files[path].get("open"):
                continue  # ``impact`` has this doubt already
            nowhere = {"total": 0, "at": []}
            entry = added.get(node.name) or mentions.get(node.name, nowhere)
            places = [place.rpartition(":") for place in entry["at"]]
            if entry["total"] > len(places) or any(
                file != path or not node.line_start <= int(line) <= node.line_end
                for file, _, line in places
            ):
                continue
            place = f"{path}:{node.line_start}"
            if place not in entry["at"]:
                at = [place, *entry["at"]][:MAX_PLACES]
                entry = {"total": entry["total"] + 1, "at": at}
            added[node.name] = entry
            node.metadata["named_beside"] = True  # or it is taken for recursion
        return dict(sorted({**mentions, **added}.items())) if added else mentions

    def _link_script_imports(self, others: list[SourceText]) -> None:
        """Tell each script which functions and modules its imports stand for."""
        names = self._ts_names
        if names is None:
            return
        parser = TypeScriptParser()
        for text in others:
            if not text.path.endswith(_PY_EXTENSION):
                names.add_imports(parser.imports_of(text.text, text.path))
        for text in self._texts.values():
            if text.parsed and text.path.endswith(HTML_EXTENSIONS):
                # scripts the page parser leaves out: `type="text/typescript"`
                markup = split_page(text.text)[1]
                names.add_imports(parser.imports_of(markup, text.path), known=True)
        texts = {**self._texts, **{text.path: text for text in others}}
        for path, table in names.imports.items():
            text = texts.get(path)
            if text is None:
                continue
            for local, (source, exported) in table.items():
                node_id = names.resolve(path, local)
                made = names.made(path, local)
                if node_id:
                    name = self.graph.nodes[node_id].name
                    if name != local:
                        text.aliases[local] = name
                    if made:
                        text.also[name] = self.graph.nodes[made].name
                    continue
                if made and self.graph.nodes[made].name != local:
                    text.aliases[local] = self.graph.nodes[made].name
                target = names.resolver.resolve(source, path)
                if target is None:
                    # Reached by an alias CBM does not know. Under its own name a
                    # function is found in the text, a default export is not.
                    if exported in ("default", "*"):
                        for file in names.resolver.similar(source):
                            self._files[file].setdefault("default_used_in", path)
                elif exported == "*" or (
                    exported == "default" and "module.exports" in texts[target].text
                ):
                    text.modules[local] = target
        loaded: set[str] = set()
        for path, source in names.loaded:
            target = names.resolver.resolve(source, path)
            loaded.update([target] if target else names.resolver.similar(source))
        for text in texts.values():
            if text.path.endswith(_PY_EXTENSION):
                continue
            if not any(hint in text.text for hint in _LOADED_HINTS):
                continue
            for match in _LOADED_FOLDER.finditer(text.text):
                pattern = next(filter(None, match.groups()))
                loaded.update(names.resolver.under(pattern, text.path))
        self._mark_open(loaded, "loaded_whole")
        if self._late:
            self._mark_taken_late(names)

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # `lazy(() => import("./page"))` uses the default export of the file. Where that
    # is all that loads it, "loaded as a whole" is no doubt about this function.
    def _mark_taken_late(self, names: "_TsNames") -> None:
        passes_on = self._passes_on(names)
        others = self._loaded_unclearly(names.resolver)
        if others is None:
            return
        others |= self._named_elsewhere(names.resolver, passes_on)
        others = _all_from(others, passes_on)
        for _, _, function in self._late:
            path = _posix(self.graph.nodes[function].file_path)
            if path not in others:
                taken = {*self._files[path].get("taken_late", ()), function}
                self._files[path]["taken_late"] = sorted(taken)

    def _passes_on(self, names: "_TsNames") -> dict[str, set[str]]:
        """{file: those it exports as well}; who loads the first has the others too."""
        result: dict[str, set[str]] = {}
        for path, info in self._files.items():
            result[path] = {*names.passed_on(path)}
            if posixpath.basename(path).startswith("index."):
                result[path].update(info.get("imports", ()))
        return result

    def _loaded_unclearly(self, resolver: "_TsImportResolver") -> set[str] | None:
        """The files some `import(...)` may load without a path that leads to one.

        None when that is any file, as with `import(path)`.
        """
        if self._scripts is None:
            return None
        found: set[str] = set()
        for text in self._scripts:
            loaded = loaded_in(text.text)
            if not loaded.is_clear:
                return None
            for source in loaded.files:
                if resolver.resolve(source, text.path) is None:
                    # an alias, or a way out of the project and in again
                    name = posixpath.basename(source.rstrip("/"))
                    found.update(resolver.similar(f"/{name}"))
            for pattern in loaded.folders:
                files = resolver.under(pattern, text.path)
                folder = posixpath.join(posixpath.dirname(text.path), pattern)
                is_known = pattern[:1] == "." and not _leaves_the_root(folder)
                if not files and not is_known:
                    return None
                found |= files
        return found

    def _named_elsewhere(
        self, resolver: "_TsImportResolver", passes_on: dict[str, set[str]]
    ) -> set[str]:
        """The files that are named in more places than those in ``self._late``."""
        passed_by: dict[str, set[str]] = {}
        for path, passed in passes_on.items():
            for target in passed:
                passed_by.setdefault(target, set()).add(path)
        known = Counter((path, target) for path, target, _ in self._late)
        words = words_for(_all_from({target for _, target in known}, passed_by))
        places: Counter[tuple[str, str]] = Counter()
        for text in self._scripts or ():
            for source in files_named(text.text, words):
                # "page" alone is any word, and ``_loaded_unclearly`` saw all imports
                if "/" in source or source[0] == "." or source.endswith(_TS_EXTENSIONS):
                    target = resolver.resolve(source, text.path)
                    if target:
                        places[text.path, target] += 1
        return {
            target for (path, target), n in places.items() if n > known[path, target]
        }

    def _note_python_module(self, edge: Edge, path: str, target: str | None) -> None:
        """Remember which name of the file ``path`` stands for a whole module."""
        name = edge.target.rpartition(".")[2]
        if target is None:
            return
        if _strip_extension(target).replace("/__init__", "").endswith(name):
            if self._python_import_file(edge.target, path, whole=True) == target:
                self._texts[path].modules[edge.metadata.get("as", name)] = target

    def _mark_open(self, paths: set[str], state: str) -> None:
        """Set why the functions of these files may have users CBM cannot see.

        What an index file passes on is reached with it.
        """
        queue = sorted(paths)
        for path in queue:  # grows while it is read
            if self._files[path].get("open") == state:
                continue
            self._files[path]["open"] = state
            if posixpath.basename(path).startswith(("__init__.", "index.")):
                queue.extend(self._files[path].get("imports", ()))

    def _ts_resolver(self) -> "_TsImportResolver":
        return _TsImportResolver(self.config.project_root, self._files)

    def _python_import_file(
        self, target: str, importer: str, whole: bool = False
    ) -> str | None:
        """The project file a dotted import target lives in, if any.

        Tries the target and its parents as module ids, then the same below
        the importing file's packages (relative imports, ``src`` layouts). With
        ``whole`` the target has to be a module itself, not a name inside one.
        """
        parts = target.split(".")
        last = len(parts) - 1 if whole else 0
        importer_parts = _strip_extension(importer).split("/")[:-1]
        for cut in range(len(importer_parts), -1, -1):
            prefix = importer_parts[:cut]
            for end in range(len(parts), last, -1):
                module = ".".join(prefix + parts[:end])
                for candidate in (module, f"{module}.__init__"):
                    path = self._python_modules.get(candidate)
                    if path:
                        return path
            if cut == 0:
                break
        # the same search with the absolute form last, for ids trimmed by base_module
        for end in range(len(parts), last, -1):
            module = ".".join(parts[:end])
            for candidate in (module, f"{module}.__init__"):
                path = self._python_modules.get(candidate)
                if path:
                    return path
        return None

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # CM-S3-04: Match nodes against config.flows patterns (fnmatch on node id)
    def _apply_flow_patterns(self) -> None:
        if not self.config.flows:
            return
        import fnmatch

        for flow_name, patterns in self.config.flows.items():
            for node in self.graph.nodes.values():
                for pat in patterns:
                    if fnmatch.fnmatch(node.id, pat) or fnmatch.fnmatch(node.name, pat):
                        existing = node.metadata.get("flows", [])
                        if flow_name not in existing:
                            node.metadata["flows"] = existing + [flow_name]
                        break

    # CM-S4-01: Override node domains from config.domains patterns.
    # Patterns are fnmatch globs tested against the node's file path (posix,
    # relative to project root) and the node id. First matching domain in the
    # config's insertion order wins; nodes with no match keep the parser's guess.
    def _apply_domain_overrides(self) -> None:
        if not self.config.domains:
            return
        import fnmatch

        for node in self.graph.nodes.values():
            path = (node.file_path or "").replace("\\", "/")
            for domain, patterns in self.config.domains.items():
                matched = False
                for pat in patterns:
                    if fnmatch.fnmatch(path, pat) or fnmatch.fnmatch(node.id, pat):
                        node.module_domain = domain
                        matched = True
                        break
                if matched:
                    break

    def _deduplicate_edges(self) -> None:
        """Remove duplicate edges."""
        seen: set[tuple[str, str, str]] = set()
        unique: list[Edge] = []
        for edge in self.graph.edges:
            key = (edge.source, edge.target, edge.edge_type.value)
            if key not in seen:
                seen.add(key)
                unique.append(edge)
        self.graph.edges = unique


# HC-AI | ticket: FDD-TOOL-CODEMAP
# STACK-102: part of every cache key. Raise it when the parsers record something
# new, so that results an older version left in the cache are parsed again. Here
# that is: exports, base classes, names of imports, and files that failed (stored
# as empty before).
_PARSE_REVISION = "3"

# VIBE-102: helpers for content fingerprints and TypeScript import resolution
_TS_EXTENSIONS = (".tsx", ".ts", ".jsx", ".js", ".mjs", ".cjs", ".mts", ".cts")
_PY_EXTENSION = ".py"
# HC-AI | ticket: FDD-TOOL-CODEMAP
# Whose `lazy`, `dynamic` and `defineAsyncComponent` use the default export
_LAZY_FROM = ("react", "next/dynamic", "vue", "preact/compat", "solid-js")
# With no import, as where the build adds it; `this.lazy(...)` is none of them
_LAZY_GLOBALS = ("React", "Vue", "lazy", "dynamic", "defineAsyncComponent")
# The edge to a function of a script that is named and not called. ``via`` alone does
# not say that: `api.cancel()` runs the function that `api` lists as `cancel`.
_HANDED_ON = {"via": "value", "handed": True}
# `export * from` chains longer than this are not followed
_MAX_REEXPORT_DEPTH = 5
# STACK-102: a folder loaded by pattern: import.meta.glob("./pages/*.tsx"),
# require.context("./pages"), import(`./pages/${name}`)
_LOADED_FOLDER = re.compile(
    r"\bimport\.meta\.glob\w*(?:<[^>()]*>)?\(\s*\[?\s*['\"`]([^'\"`\n]+)"
    r"|\brequire\.context\(\s*['\"`]([^'\"`\n]+)"
    r"|\b(?:import|require)\(\s*`([^'\"`\n]*\$\{)"
)
_LOADED_HINTS = ("import.meta.glob", "require.context", "import(`", "require(`")


def _read_source(file_path: Path) -> tuple[str, list[str]]:
    """Return (sha256 of the bytes, text lines); empty values if unreadable."""
    try:
        raw = file_path.read_bytes()
    except OSError:
        return "", []
    try:
        text = decode_source(raw)
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace")
    return hashlib.sha256(raw).hexdigest(), text.splitlines()


# HC-AI | ticket: FDD-TOOL-CODEMAP
def _import_kind(edge: Edge) -> str:
    """How an IMPORTS edge uses the file: see ``mentions.open_files``."""
    if edge.metadata.get("star"):
        return "star"
    names = edge.metadata.get("names", {})
    if edge.metadata.get("reexport") and "*" in names.values():
        return "whole"  # `export * as api from`: who uses what is not followed
    if edge.metadata.get("file", "").endswith(_PY_EXTENSION):
        return "names"
    if "names" in edge.metadata or edge.metadata.get("side_effect"):
        return "names"
    return "whole"


# HC-AI | ticket: FDD-TOOL-CODEMAP
def _leaves_the_root(path: str) -> bool:
    return posixpath.normpath(path).startswith("..")


def _all_from(start: set[str], following: dict[str, set[str]]) -> set[str]:
    """``start`` and all that ``following`` leads to from there."""
    found, waiting = set(start), list(start)
    while waiting:
        new = following.get(waiting.pop(), set()) - found
        found |= new
        waiting += new
    return found


def _posix(path: str) -> str:
    return path.replace("\\", "/")


def _strip_extension(path: str) -> str:
    for extension in _TS_EXTENSIONS + (_PY_EXTENSION,):
        if path.endswith(extension):
            return path[: -len(extension)]
    return path


def _ancestors(folder: str) -> list[str]:
    """``a/b/c`` → ``["a/b/c", "a/b", "a", ""]``."""
    parts = [part for part in folder.split("/") if part and part != "."]
    return ["/".join(parts[:end]) for end in range(len(parts), -1, -1)]


def _strip_json_comments(text: str) -> str:
    """JSON text without `//` and `/* */` comments and trailing commas."""
    out: list[str] = []
    index = 0
    in_string = False
    while index < len(text):
        char = text[index]
        if in_string:
            out.append(char)
            if char == "\\" and index + 1 < len(text):
                out.append(text[index + 1])
                index += 1
            elif char == '"':
                in_string = False
            index += 1
        elif char == '"':
            in_string = True
            out.append(char)
            index += 1
        elif text.startswith("//", index):
            end = text.find("\n", index)
            index = len(text) if end < 0 else end
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            index = len(text) if end < 0 else end + 2
        else:
            out.append(char)
            index += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


# HC-AI | ticket: FDD-TOOL-CODEMAP
# VIBE-102: which function a name in a TypeScript/JavaScript file stands for.
# STACK-102 made it a class: files that are not parsed are asked about as well.
class _TsNames:
    """Follow the imports and re-exports of every file to a function."""

    def __init__(
        self,
        graph: Graph,
        resolver: "_TsImportResolver",
        objects: list[tuple[str, dict[str, Any]]],
    ) -> None:
        self.resolver = resolver
        self._nodes = graph.nodes
        # functions and classes by (file, name); methods are reached by name
        # only through their class, so they are left out
        self._declared: dict[tuple[str, str], str] = {}
        self._default: dict[str, str] = {}  # file -> node id
        self._whole: dict[str, str] = {}  # the same, for `module.exports = name`
        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # The same three for wrapped values. They are looked up apart, and only add to
        # what is found without them: `export *` can have another function of a name.
        self._made: dict[tuple[str, str], str] = {}
        self._made_default: dict[str, str] = {}
        self._made_whole: dict[str, str] = {}
        self._made_exported: set[str] = set()
        # While ``_link_wrapped`` runs, some of them have no node in the graph yet
        self._made_nodes: dict[str, Node] = {}
        for node in graph.nodes.values():
            if node.metadata.get("language") != "typescript" or node.parent_class:
                continue
            if "wrapped" in node.metadata:
                self.add_made(node)
                continue
            path = _posix(node.file_path)
            self._declared.setdefault((path, node.name), node.id)
            if node.metadata.get("export_default"):
                self._default[path] = node.id
                if node.metadata["export_default"] == "module.exports":
                    self._whole[path] = node.id
        # What each file imports by name, and what it passes on (re-exports)
        self.imports: dict[str, dict[str, tuple[str, str]]] = {}
        self._reexports: dict[str, list[tuple[str, dict[str, str] | None]]] = {}
        # (file, what it loads) for `import("./x")`, which names no function
        self.loaded: list[tuple[str, str]] = []
        self.add_imports(graph.edges)
        self._add_objects(objects)

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # Functions that a wrapper makes, `const Card = memo(() => ...)`
    def add_made(self, node: Node) -> None:
        path = _posix(node.file_path)
        self._made[path, node.name] = node.id
        self._made_nodes[node.id] = node
        if "exported" in node.metadata:
            self._made_exported.add(node.id)
        how = node.metadata.get("export_default")
        if how:
            self._made_default[path] = node.id
        if how == "module.exports":
            self._made_whole[path] = node.id

    def drop_made(self, node: Node) -> None:
        path = _posix(node.file_path)
        self._made.pop((path, node.name), None)
        self._made_nodes.pop(node.id, None)
        self._made_exported.discard(node.id)
        for table in (self._made_default, self._made_whole):
            if table.get(path) == node.id:
                del table[path]

    def made(self, path: str, name: str) -> str | None:
        """The wrapped value that ``name`` is in the file ``path``."""
        if not self._made:
            return None
        imported = self.imports.get(path, {}).get(name)
        if not imported:
            return self._made.get((path, name))
        source, exported = imported
        target = self.resolver.resolve(source, path)
        if target is None:
            return None
        if exported == "*":
            return self._made_whole.get(target)
        found = self._made_export(target, exported)
        if not found and exported == "default" and target not in self._default:
            found = self._made_export(target, name)  # as in ``resolve``
        return found

    def is_library(self, path: str, by: str) -> bool:
        """True when it is known what ``by`` takes of a late import: see ``Wrapped``."""
        if by in ("", STATED):
            return by == STATED
        source, _ = self.imports.get(path, {}).get(by, ("", ""))
        return source in _LAZY_FROM or not source and by in _LAZY_GLOBALS

    def passed_on(self, path: str) -> Iterator[str]:
        """The files whose functions ``path`` exports as well."""
        for source, _ in self._reexports.get(path, []):
            target = self.resolver.resolve(source, path)
            if target:
                yield target

    def is_only(self, path: str, local: str, node_id: str) -> bool:
        """True when an import surely is this function, and no whole module as well."""
        if self.imports.get(path, {}).get(local, ("", "*"))[1] == "*":
            return False
        return self.surely(path, local) == node_id

    def is_exported(self, made: str | None) -> bool:
        return made in self._made_exported

    def _made_export(self, path: str, name: str, depth: int = 0) -> str | None:
        """The wrapped value that a file exports as ``name``."""
        local = self._exports.get(path, {}).get(name, name)
        found = self._made.get((path, local))
        if name == "default":
            found = self._made_default.get(path)
        if found or depth >= _MAX_REEXPORT_DEPTH:
            return found
        hops = self._export_hops(path, name)
        if local != name and local in self.imports.get(path, {}):
            hops.append(self.imports[path][local])
        for source, original in hops:
            target = self.resolver.resolve(source, path)
            if target and target != path:
                found = self._made_export(target, original, depth + 1)
                if found:
                    return found
        return None

    def surely(self, path: str, local: str) -> str | None:
        """The function that an import stands for, if that is certain."""
        source, exported = self.imports.get(path, {}).get(local, ("", ""))
        target = self.resolver.resolve(source, path) if source else None
        if target is None:
            return None
        if exported == "*":
            return self._whole.get(target) or self._made_whole.get(target)
        return self.exported(target, exported)

    def exported(self, path: str, name: str) -> str | None:
        """The one function that a file exports as ``name``, if that is certain.

        To ``_link_wrapped`` it may be a wrapped value that has no node yet.
        """
        return self._also_made(
            lambda made: self._module_function(path, name, made, default=True)
        )

    def _also_made(self, find: Callable[[bool], str | None]) -> str | None:
        """What ``find`` says, and if that is nothing, what it says with the wrapped
        values: a second function of the name must not make the first one unclear."""
        found = find(False)
        return find(True) if not found and self._made else found

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # The functions of objects, `const api = { save() {}, cancel: stop }`
    def _add_objects(self, notes: list[tuple[str, dict[str, Any]]]) -> None:
        # (file, variable) -> {"ids": {name: node id}, "names": {name: import}}
        self._objects: dict[tuple[str, str], dict[str, dict[str, str]]] = {}
        # file -> {exported name: variable}, where they differ
        self._exports: dict[str, dict[str, str]] = {}
        # what the file itself exports, where it also has `export *`
        self._own: dict[str, list[str]] = {}
        # what `api.save = other` changes in any file: names, "*" for all
        self._changed: dict[tuple[str, str], set[str]] = {}
        for path, note in notes:
            self._exports[path] = note["exports"]
            self._own[path] = note["own"]
            for name, record in note["objects"].items():
                self._objects[path, name] = record
        for path, note in notes:
            for local, members in note["changed"].items():
                holder = self._imported_holder(path, local)
                if holder:
                    self._changed.setdefault(holder, set()).update(members)

    def method(self, path: str, receiver: str, name: str) -> str | None:
        """The function that ``receiver.name()`` runs, where that is imported."""
        return self._also_made(lambda made: self._method(path, receiver, name, made))

    def _method(self, path: str, receiver: str, name: str, made: bool) -> str | None:
        holder = self._imported_holder(path, receiver)
        if holder is None or {name, "*"} & self._changed.get(holder, set()):
            return None
        home, variable = holder
        if variable == "*":
            return self._module_function(home, name, made)
        record = self._objects[holder]
        node = self._nodes.get(record["ids"].get(name, ""))
        if node is not None:
            return node.id if _posix(node.file_path) == home else None
        listed = record["names"].get(name)
        if not listed:
            return None
        return self.resolve(home, listed) or self.made(home, listed)

    def _imported_holder(self, path: str, local: str) -> tuple[str, str] | None:
        source, exported = self.imports.get(path, {}).get(local, ("", ""))
        target = self.resolver.resolve(source, path) if source else None
        return self._holder(target, exported) if target else None

    def _holder(self, path: str, name: str, depth: int = 0) -> tuple[str, str] | None:
        """(file, variable) of the object that ``path`` exports as ``name``.

        The variable is "*" for the module itself, as in `import * as api`.
        """
        if depth > _MAX_REEXPORT_DEPTH:
            return None
        exports = self._exports.get(path, {})
        if name == "*" and WHOLE not in exports:
            return path, "*"
        local = exports.get(WHOLE if name == "*" else name, name)
        if local != name or not self._is_from_elsewhere(path, name):
            if (path, local) in self._objects:
                return path, local
            if (path, local) in self._declared:
                return None
        return self._one_of_hops(
            path, name, local, lambda file, item: self._holder(file, item, depth + 1)
        )

    def _module_function(
        self,
        path: str,
        name: str,
        made: bool,
        depth: int = 0,
        default: bool = False,
    ) -> str | None:
        """The function that the module ``path`` exports as ``name``.

        A wrapped value only with ``made``, its default export only with ``default``.
        """
        if depth > _MAX_REEXPORT_DEPTH or (name == "default" and not default):
            return None
        local = self._exports.get(path, {}).get(name, name)
        found = self._declared.get((path, local))
        if name == "default":
            found = self._default.get(path)
        is_made = made and not found
        if is_made:
            found = self._made.get((path, local))
            if name == "default":
                found = self._made_default.get(path)
        if found and name == "default":
            return found
        if is_made and found in self._made_exported:
            return found
        if local == name and self._is_from_elsewhere(path, name):
            found = None  # what is exported is not the function of the file
        if found and local != name:
            return found
        node = (self._made_nodes if is_made else self._nodes).get(found or "")
        if node is not None and node.metadata.get("exported"):
            return node.id
        return self._one_of_hops(
            path,
            name,
            local,
            lambda file, item: self._module_function(
                file, item, made, depth + 1, default
            ),
        )

    def _passes_on(self, path: str, name: str) -> list[tuple[str, str]]:
        """Where `export { name } from` of the file ``path`` has it from."""
        passed = self._reexports.get(path, [])
        return [(s, names[name]) for s, names in passed if names and name in names]

    def _is_from_elsewhere(self, path: str, name: str) -> bool:
        """True when what the file declares as ``name`` is not what it exports."""
        if self._passes_on(path, name):
            return True
        has_star = any(names is None for _, names in self._reexports.get(path, []))
        return has_star and name not in self._own.get(path, ())

    def _one_of_hops(
        self, path: str, name: str, local: str, find: Callable[[str, str], Any]
    ) -> Any:
        """What ``find`` says of the file that ``path`` has ``name`` from."""
        imported = self.imports.get(path, {}).get(local)
        if local != name:
            hops = [imported] if imported else []
        else:
            hops = self._passes_on(path, name)
            if not hops and imported and not self._is_from_elsewhere(path, name):
                hops = [imported]
            elif not hops and name != "default":
                if name in self._own.get(path, ()):
                    return None  # it hides what `export *` has
                passed = self._reexports.get(path, [])
                hops = [(source, name) for source, names in passed if names is None]
        found = set()
        for source, item in hops:
            target = self.resolver.resolve(source, path)
            if target and target != path:
                found.add(find(target, item))
        found.discard(None)
        return found.pop() if len(found) == 1 else None

    def add_imports(self, edges: list[Edge], known: bool = False) -> None:
        """Record what the files import. With ``known``, keep the names they have."""
        for edge in edges:
            importer = edge.metadata.get("file")
            if edge.edge_type is not EdgeType.IMPORTS or not importer:
                continue
            if edge.metadata.get("type_only"):
                continue
            names = edge.metadata.get("names")
            if edge.metadata.get("reexport"):
                passed = self._reexports.setdefault(importer, [])
                if edge.metadata.get("star"):
                    passed.append((edge.target, None))
                elif isinstance(names, dict):
                    passed.append((edge.target, names))
            elif isinstance(names, dict):
                table = self.imports.setdefault(importer, {})
                for local, exported in names.items():
                    if not (known and local in table):
                        table[local] = (edge.target, exported)
            elif _import_kind(edge) == "whole":
                self.loaded.append((importer, edge.target))

    def resolve(self, path: str, name: str) -> str | None:
        """The id of the function called ``name`` in the file ``path``."""
        imported = self.imports.get(path, {}).get(name)
        if not imported:
            return self._declared.get((path, name))
        source, exported = imported
        target = self.resolver.resolve(source, path)
        if target is None:
            return None
        if exported == "*":
            # `const auth = require("./auth")`, where that is one function
            return self._whole.get(target)
        found = self._find_export(target, exported)
        if not found and exported == "default":
            # `export default memo(...)` of something the parser did not
            # mark: fall back to a declaration with the imported name
            found = self._find_export(target, name)
        return found

    def _find_export(self, path: str, name: str, depth: int = 0) -> str | None:
        """What a file exports as ``name``, followed through re-exports."""
        if name == "default":
            found = self._default.get(path)
        else:
            found = self._declared.get((path, name))
        if found or depth >= _MAX_REEXPORT_DEPTH:
            return found
        for source, original in self._export_hops(path, name):
            target = self.resolver.resolve(source, path)
            if target and target != path:
                found = self._find_export(target, original, depth + 1)
                if found:
                    return found
        return None

    def _export_hops(self, path: str, name: str) -> list[tuple[str, str]]:
        """Where a file may have what it exports as ``name`` from."""
        hops: list[tuple[str, str]] = []
        for source, names in self._reexports.get(path, []):
            if names is None:
                hops.append((source, name))
            elif name in names:
                hops.append((source, names[name]))
        # imported here and exported again without `from`
        if name in self.imports.get(path, {}):
            hops.append(self.imports[path][name])
        return hops


class _TsImportResolver:
    """Find the project file a TypeScript/JavaScript import refers to.

    In order: a relative path; the ``paths`` of the nearest ``tsconfig.json``
    or ``jsconfig.json`` above the importing file; then the usual root aliases
    (``@/x``, ``~/x``) and bare root-relative paths, tried against every
    folder above the importing file, nearest first, with and without ``src``.
    The last step is what makes an app that sits in a subfolder of the scanned
    project resolve. A package import simply matches no file.
    """

    def __init__(self, project_root: Path, files: object) -> None:
        self._root = project_root
        self._stems = {
            _strip_extension(path): path
            for path in files  # type: ignore[attr-defined]
            if path.endswith(_TS_EXTENSIONS)
        }
        self._configs: dict[str, tuple[str, dict[str, list[str]]] | None] = {}

    def __bool__(self) -> bool:
        return bool(self._stems)

    def resolve(self, source: str, importer: str) -> str | None:
        for stem in self._candidates(source, posixpath.dirname(importer)):
            path = self._stems.get(stem) or self._stems.get(f"{stem}/index")
            if path:
                return path
        return None

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # STACK-102: files an import may mean when it does not name one exactly
    def similar(self, source: str) -> list[str]:
        """Files named like an aliased import that fits none: `@lib/auth`."""
        if source.startswith(".") or "/" not in source:
            return []
        name = posixpath.basename(_strip_extension(source.rstrip("/")))
        ends = (name, f"{name}/index")
        return [
            path
            for stem, path in self._stems.items()
            if stem in ends or stem.endswith(tuple(f"/{end}" for end in ends))
        ]

    def under(self, pattern: str, importer: str) -> set[str]:
        """Files a pattern can load: `./pages/*.tsx`, `./pages/${name}`."""
        fixed = re.split(r"[*{$\[(]", pattern, maxsplit=1)[0]
        if fixed == pattern:
            fixed = f"{pattern.rstrip('/')}/"  # a folder, given as such
        folder, _, start = fixed.rpartition("/")
        if fixed.startswith("."):
            joined = posixpath.join(posixpath.dirname(importer), folder)
            folders = [posixpath.normpath(joined)]
        else:
            folders = self._candidates(folder.lstrip("/"), posixpath.dirname(importer))
        for found in folders if folder else ():
            prefix = "" if found in ("", ".") else f"{found}/"
            files = {p for p in self._stems.values() if p.startswith(prefix + start)}
            if files:
                return files
        return set()

    def _candidates(self, source: str, folder: str) -> list[str]:
        if source.startswith("."):
            joined = posixpath.normpath(posixpath.join(folder, source))
            return [_strip_extension(joined)]
        stems = self._from_config(source, folder)
        rest = source[2:] if source.startswith(("@/", "~/")) else source
        for base in _ancestors(folder):
            for prefix in (base, posixpath.join(base, "src")):
                stems.append(_strip_extension(posixpath.join(prefix, rest)))
        return stems

    def _from_config(self, source: str, folder: str) -> list[str]:
        config = None
        for base in _ancestors(folder):
            if base not in self._configs:
                self._configs[base] = self._read_config(base)
            if self._configs[base]:
                config = self._configs[base]
                break
        if not config:
            return []
        base_url, paths = config
        stems: list[str] = []
        for pattern, targets in paths.items():
            head, star, tail = pattern.partition("*")
            if star:
                if not (source.startswith(head) and source.endswith(tail)):
                    continue
                if len(source) < len(head) + len(tail):
                    continue
                middle = source[len(head) : len(source) - len(tail)]
            elif source == pattern:
                middle = ""
            else:
                continue
            for target in targets:
                joined = posixpath.join(base_url, target.replace("*", middle))
                stems.append(_strip_extension(posixpath.normpath(joined)))
        return stems

    def _read_config(self, folder: str) -> tuple[str, dict[str, list[str]]] | None:
        for name in ("tsconfig.json", "jsconfig.json"):
            path = self._root / folder / name
            if not path.is_file():
                continue
            try:
                text = decode_source(path.read_bytes())
                options = json.loads(_strip_json_comments(text)).get(
                    "compilerOptions", {}
                )
                paths = options.get("paths")
                base_url = options.get("baseUrl")
            except (OSError, ValueError, AttributeError):
                continue
            if not isinstance(paths, dict):
                if not isinstance(base_url, str):
                    continue
                paths = {"*": ["*"]}  # baseUrl alone: bare imports start there
            base = posixpath.normpath(posixpath.join(folder, base_url or "."))
            cleaned = {
                key: [item for item in value if isinstance(item, str)]
                for key, value in paths.items()
                if isinstance(value, list)
            }
            return ("" if base == "." else base), cleaned
        return None


# HC-AI | ticket: FDD-TOOL-CODEMAP
# CBM-P1-01: Git info helpers for snapshot metadata
def _collect_git_info(project_root: Path) -> dict[str, str]:
    """Collect git commit SHA and branch from the project root.

    Returns dict with ``commit_sha`` and ``branch`` keys.
    Falls back gracefully if git is unavailable or detached HEAD.
    """
    info: dict[str, str] = {"commit_sha": "", "branch": ""}
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            cwd=str(project_root),
            timeout=5,
        )
        if sha.returncode == 0:
            info["commit_sha"] = sha.stdout.strip()

        branch = subprocess.run(
            ["git", "branch", "--show-current"],
            capture_output=True,
            text=True,
            cwd=str(project_root),
            timeout=5,
        )
        if branch.returncode == 0:
            info["branch"] = branch.stdout.strip() or "detached"
    except (FileNotFoundError, subprocess.TimeoutExpired):
        logger.debug("git not available, metadata will have empty git fields")
    return info


def _auto_label(git_info: dict[str, str]) -> str:
    """Generate automatic label from branch + short SHA + timestamp.

    Format: ``{branch}_{sha}_{YYYYMMDD_HHMM}`` (e.g. ``main_a7bd55e_20260412_1430``).
    """
    branch = git_info.get("branch", "unknown") or "unknown"
    sha = git_info.get("commit_sha", "unknown") or "unknown"
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
    # Sanitize branch name for filesystem safety
    safe_branch = branch.replace("/", "_").replace("\\", "_")
    return f"{safe_branch}_{sha}_{ts}"
