# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Graph Builder — orchestrates parsers and builds the complete graph."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import posixpath
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from codebase_map import __version__
from codebase_map.config import Config, SourceConfig
from codebase_map.fingerprint import HASH_LENGTH, module_level_hash
from codebase_map.graph.cache import BuildCache, CacheStats
from codebase_map.graph.mentions import (
    SourceText,
    find_mentions,
    find_unread,
    open_files,
)
from codebase_map.graph.models import Edge, EdgeType, Graph, Node, NodeType
from codebase_map.parsers.base import BaseParser, decode_source
from codebase_map.parsers.html_parser import (
    HTML_EXTENSIONS,
    HtmlParser,
    is_codebase_map_export,
    split_page,
)
from codebase_map.parsers.python_parser import (
    IN_CLASS,
    IN_MODULE,
    STDLIB,
    PythonFile,
    PythonParser,
)
from codebase_map.parsers.typescript_parser import TypeScriptParser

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
        self._shared_ids: set[str] = set()  # module ids that several files have
        self._kept: _Kept | None = None  # where functions are kept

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
        self._resolve_python_calls()
        self._link_python_values()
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
                        self.graph.add_node(node)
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
                self.graph.add_node(node)

            self._add_edges(rel, edges)

            # Update cache with fresh parse results. A file that failed is not
            # cached, or the next build would take it for an empty one.
            if self.use_cache and not parser.failure:
                # Nodes already have rel_path set
                self._cache.update(rel_path, cache_key, nodes, edges)

            self._cache_stats.parsed_files += 1
            self._record_file(rel, file_hash, lines, nodes, parser)

    def _add_edges(self, rel: Path, edges: list[Edge]) -> None:
        for edge in edges:
            if edge.metadata.get("via") in ("value", "names"):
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
        cannot change behaviour.
        """
        covered = [(n.line_start, n.line_end or n.line_start) for n in nodes]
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
        if not resolver:
            return

        names = self._ts_names = _TsNames(self.graph, resolver)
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
            if resolved:
                edge.target = resolved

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
    # the others stay "mentions".
    def _link_python_values(self) -> None:
        values = [item for item in self._values if item[1].metadata["via"] == "value"]
        if not values:
            return
        names = _PythonNames(
            self.graph,
            self._python_modules,
            self._shared_ids,
            self._values,
            self._texts,
        )
        nodes = self.graph.nodes
        store = _Kept(names, self.graph, self._texts)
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
            kept.append(edge)
        for path, edge in values:
            info = edge.metadata
            target = names.find(edge.target, path, *info["is"])
            if not target or not (info.get("module") or edge.source in nodes):
                continue
            places = {tuple(place) for place in info["at"]}
            self._texts[path].linked.update(places)
            if not _is_property(nodes[target]):  # its value is handed on instead
                if not store.add(nodes[target].name, path, edge.source, info):
                    self._texts[path].open.update(places)
            if edge.source == target or (edge.source, target) in known:
                continue
            known.add((edge.source, target))
            metadata = {"via": "value"}
            if info.get("module"):
                metadata["module_level"] = path
            kept.append(Edge(edge.source, target, EdgeType.CALLS, metadata))
        self.graph.edges = kept
        store.finish()
        self._kept = store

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
        for edge in self.graph.edges:
            path = edge.metadata.get("module_level")
            if not path:
                kept.append(edge)
            elif edge.target in self.graph.nodes:
                calls.setdefault(path, set()).add(edge.target)
            elif path in self._texts and (
                # in a page, also a name that one of its scripts imports
                "." in edge.target
                or path.endswith(HTML_EXTENSIONS)
            ):
                # `presets.zero.make()`: STACK-102 must not take another call to
                # a function named `make` for this one
                self._texts[path].missed.add(edge.target.rpartition(".")[2])
        self.graph.edges = kept
        for path, targets in calls.items():
            if path in self._files:
                self._files[path]["calls"] = sorted(targets)

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # STACK-102: the parts of the project the graph says nothing about
    def _collect_unknowns(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """``(unread files, names used without an edge)`` for the metadata."""
        unread, others = find_unread(self.config, self._files, self._failures)
        for path in self._failures:
            self._texts[path].parsed = False
        self._link_script_imports(others)
        self.graph.metadata["files"] = self._files  # calls of top-level code
        texts = sorted([*self._texts.values(), *others], key=lambda text: text.path)
        for text in texts if self._kept else ():
            if text.path.endswith(_PY_EXTENSION):
                text.kept = self._kept.seen_from(text)
        self._texts = {}
        mentions, values = find_mentions(self.graph, texts)
        self._mark_open(values, "used_as_value")
        return unread, mentions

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
                if node_id:
                    name = self.graph.nodes[node_id].name
                    if name != local:
                        text.aliases[local] = name
                    continue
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
    if edge.metadata.get("file", "").endswith(_PY_EXTENSION):
        return "names"
    if "names" in edge.metadata or edge.metadata.get("side_effect"):
        return "names"
    return "whole"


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

    def __init__(self, graph: Graph, resolver: "_TsImportResolver") -> None:
        self.resolver = resolver
        # functions and classes by (file, name); methods are reached by name
        # only through their class, so they are left out
        self._declared: dict[tuple[str, str], str] = {}
        self._default: dict[str, str] = {}  # file -> node id
        self._whole: dict[str, str] = {}  # the same, for `module.exports = name`
        for node in graph.nodes.values():
            if node.metadata.get("language") != "typescript" or node.parent_class:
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
        hops: list[tuple[str, str]] = []
        for source, names in self._reexports.get(path, []):
            if names is None:
                hops.append((source, name))
            elif name in names:
                hops.append((source, names[name]))
        # imported here and exported again without `from`
        if name in self.imports.get(path, {}):
            hops.append(self.imports[path][name])
        for source, original in hops:
            target = self.resolver.resolve(source, path)
            if target and target != path:
                found = self._find_export(target, original, depth + 1)
                if found:
                    return found
        return None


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
# STACK-103: which function a name in a Python file stands for. `_resolve_python_calls`
# matches by the end of an id; this follows the import, because a wrong link would
# be taken for a fact.
class _PythonNames:
    """Follow imports, re-exports and `load = cache(_load)` to one function."""

    def __init__(
        self,
        graph: Graph,
        modules: dict[str, str],
        shared_ids: set[str],
        found: list[tuple[str, Edge]],
        texts: dict[str, SourceText],
    ) -> None:
        self._texts = texts
        self._modules = {k: v for k, v in modules.items() if k not in shared_ids}
        self._words = {word for name in modules for word in name.split(".")}
        self._paths = set(modules.values())
        self._by_stem: dict[str, list[str]] = {}
        for path in sorted(self._paths):
            stem = _module_stem(path)
            self._by_stem.setdefault(posixpath.basename(stem), []).append(path)
        self._located: dict[tuple[str, str, bool], str | None] = {}
        self.records: dict[str, dict[str, Any]] = {}
        self._ids: dict[str, str] = {}  # path -> module id
        self._imports: dict[str, dict[str, tuple[bool, int]]] = {}
        self._hidden: set[tuple[str, str]] = set()
        # (path, name) -> what one assignment makes it of: [(target, is, how)]
        self._given: dict[tuple[str, str], list[tuple[str, list[Any], str]]] = {}
        self._unsure: set[tuple[str, str]] = set()
        for path, edge in found:
            info = edge.metadata
            if info["via"] == "names":
                self.records[path] = info
                self._ids[path] = edge.source
                self._hidden.update(map(tuple, info["hidden"]))
                self._unsure.update((path, name) for name in info["unsure"])
            elif "as" in info:
                made_of = (edge.target, info["is"], info["how"])
                self._given.setdefault((path, info["as"]), []).append(made_of)
        self.given = {name.rpartition(".")[2] for _, name in self._given}
        self._declared: dict[tuple[str, str], str] = {}
        for node in graph.nodes.values():
            path = _posix(node.file_path)
            owner = node.parent_class.rpartition(".")[2]
            name = f"{owner}.{node.name}" if owner else node.name
            if (path, name) not in self._unsure and (path, owner) not in self._unsure:
                self._declared[path, name] = node.id

    def find(
        self,
        target: str,
        path: str,
        exact: bool,
        known: int,
        called: bool = False,
        depth: int = 0,
    ) -> str | None:
        """The function that ``target``, as written in the file ``path``, is.

        ``exact`` says that it starts with a module id, ``known`` how many of its
        words surely name a module. With ``called`` a name for a wrapped function
        counts as that function: `load()` runs `_load`, but `load` itself is
        another object.
        """
        home = self.home(target, path, exact, known)
        if not home or not home[1]:
            return None
        return self._member(*home, called, depth)

    def home(
        self, target: str, path: str, exact: bool, known: int
    ) -> tuple[str, list[str]] | None:
        """The file that ``target`` leads to and what is left of it there.

        `bus` in `from shop import bus` is a name of `shop/__init__.py` when that
        file gives it a value, and only else the file `shop/bus.py`.
        """
        parts = target.split(".")
        for end in range(len(parts), 0, -1):
            found = self._locate(".".join(parts[:end]), path, exact)
            if not found:
                continue
            folders = _module_stem(found).split("/")
            for at in range(max(known, 1), end):
                package = "/".join([*folders[: at - end], "__init__.py"])
                if package != path and self._binds(package, parts[at]):
                    return package, parts[at:]
            return found, parts[end:]
        return None

    def _binds(self, path: str, name: str, seen: frozenset[str] = frozenset()) -> bool:
        """True when a file gives ``name`` a value, or may do so.

        A module `__getattr__` makes the names it knows, which stand in the file as
        strings.
        """
        record = self.records.get(path)
        if record is None or path in seen:
            return False
        if name in record["imports"] or name in record["variables"]:
            return True
        if (path, name) in self._declared or (path, name) in self._unsure:
            return True
        text = self._texts[path].text if (path, "__getattr__") in self._declared else ""
        if f'"{name}"' in text or f"'{name}'" in text:
            return True
        for star in record["stars"]:
            home = self.home(star[0], path, *star[1:])
            if not home or home[1]:
                return True
            if self._exports(home[0], name):
                if self._binds(home[0], name, seen | {path}):
                    return True
        return False

    def _exports(self, path: str, name: str) -> bool:
        """True when `import *` takes ``name`` from a file, if it is there."""
        listed = self.records.get(path, {}).get("exports")
        return listed is None or name in listed

    def id_of(self, path: str) -> str:
        return self._ids.get(path) or _strip_extension(path).replace("/", ".")

    def may_be_ours(self, target: str, exact: bool) -> bool:
        """False for `flask.g`: no module of the project has a name like that.

        `backend.app.TABLE` may be `app.py` of a map that starts inside `backend`.
        """
        words = target.split(".")
        ours = words[0] in self._words or len(words) > 2 and words[-2] in self._words
        return exact or (ours and words[0] not in STDLIB)

    def same(
        self, start: Iterable[tuple[str, str]]
    ) -> tuple[list[tuple[str, str]], set[str]]:
        """Follow variables, each as ``(path, name)``, through imports.

        Returns every ``(path, name)`` that may be the same object, and the names
        whose file is not known.
        """
        found = list(dict.fromkeys(start))
        lost: set[str] = set()
        seen = set(found)
        for path, name in found:  # grows while it is read
            record = self.records.get(path)
            if record is None:
                lost.add(name)
                continue
            bound = name in record["variables"] or (path, name) in self._declared
            targets = [record["imports"].get(name), *record["maybe"].get(name, ())]
            for target in targets:
                if target:
                    bound = bound or target is targets[0]
                    self._lead(path, target, found, seen, lost)
            for star in record["stars"] if not bound or name in record["maybe"] else ():
                home = self.home(star[0], path, *star[1:])
                if not home or home[1] or self._exports(home[0], name):
                    target = [f"{star[0]}.{name}", star[1], star[2]]
                    self._lead(path, target, found, seen, lost)
        return found, lost

    def _lead(
        self,
        path: str,
        target: Any,
        found: list[tuple[str, str]],
        seen: set[tuple[str, str]],
        lost: set[str],
    ) -> None:
        home = self.home(target[0], path, *target[1:])
        if home and len(home[1]) == 1:
            if (home[0], home[1][0]) not in seen:
                seen.add((home[0], home[1][0]))
                found.append((home[0], home[1][0]))
        elif not home and self.may_be_ours(target[0], target[1]):
            lost.add(target[0].rpartition(".")[2])

    def called(self, path: str, edge: Edge, caller: Node | None) -> str | None:
        """The function behind a call that `_resolve_python_calls` left open."""
        if path not in self.records or (edge.source, edge.target) in self._hidden:
            return None
        root, _, rest = edge.target.partition(".")
        if root in ("self", "cls"):
            owner = caller.parent_class.rpartition(".")[2] if caller else ""
            return self._made_of(path, f"{owner}.{rest}", True, 0)
        if path not in self._imports:
            record = self.records[path]
            self._imports[path] = {
                target: (exact, known)
                for table in (record["inner"], record["imports"])
                for target, exact, known in table.values()
            }
        imports, start = self._imports[path], edge.target
        while start:
            if start in imports:
                return self.find(edge.target, path, *imports[start], called=True)
            start = start.rpartition(".")[0]
        own = f"{self._ids[path]}."
        name = edge.target[len(own) :] if edge.target.startswith(own) else edge.target
        return self._made_of(path, name, True, 0)

    def _member(
        self, path: str, rest: list[str], called: bool, depth: int
    ) -> str | None:
        name = ".".join(rest)
        found = self._declared.get((path, name))
        if found or depth >= _MAX_REEXPORT_DEPTH:
            return found
        if (path, name) in self._given:
            return self._made_of(path, name, called, depth)
        imported = self.records.get(path, {}).get("imports", {}).get(rest[0])
        if not imported:
            return None
        target = ".".join([imported[0], *rest[1:]])
        return self.find(target, path, *imported[1:], called, depth + 1)

    def _made_of(self, path: str, name: str, called: bool, depth: int) -> str | None:
        """The one function that a name is given, by itself or in a wrapper."""
        if depth >= _MAX_REEXPORT_DEPTH:
            return None
        allowed = ("same", "call") if called else ("same",)
        found: dict[str, bool] = {}
        for target, start, how in self._given.get((path, name), ()):
            through = called or how != "same"
            function = self.find(target, path, *start, through, depth + 1)
            if function:
                found[function] = how in allowed or found.get(function, False)
        return next(iter(found)) if list(found.values()) == [True] else None

    def _locate(self, module: str, importer: str, exact: bool) -> str | None:
        """The file of a module, None when there is none or more than one."""
        folder = posixpath.dirname(importer)
        key = (module, "" if exact else folder, exact)
        if key not in self._located:
            if exact:
                both = (module, f"{module}.__init__")
                found = {self._modules[i] for i in both if i in self._modules}
            else:
                found = self._search(module, folder)
            self._located[key] = found.pop() if len(found) == 1 else None
        return self._located[key]

    def _search(self, module: str, folder: str) -> set[str]:
        """Files that an absolute import can mean.

        Python looks in folders of its search path, and none of those is itself a
        package. That is why `import json` in a package with a `json.py` does not
        mean that file.
        """
        top, _, rest = module.partition(".")
        if top in STDLIB:
            return set()
        stem = module.replace(".", "/")
        near = {f"{base}/{stem}".lstrip("/") for base in _ancestors(folder)}
        found: set[str] = set()
        others: set[str] = set()
        for path in self._by_stem.get(posixpath.basename(stem), ()):
            own = _module_stem(path)
            if own != stem and not own.endswith(f"/{stem}"):
                continue
            root = own[: -len(stem)]
            if f"{root}__init__.py" in self._paths:
                continue
            if not rest and self._stands_in(path, top):
                continue
            (found if own in near else others).add(path)
        # `src/app/db.py` for `app.db` in a test; one word alone says too little
        return found or (others if rest else set())

    def _stands_in(self, path: str, package: str) -> bool:
        """True for a `redis.py` that itself imports the package `redis`."""
        record = self.records.get(path)
        if record is None:
            return False
        names = {*record["imports"], *record["variables"]}
        inner = [what for name, what in record["inner"].items() if name not in names]
        return any(
            not exact and target.split(".")[0] == package
            for target, exact, _known in (*record["imports"].values(), *inner)
        )


# HC-AI | ticket: FDD-TOOL-CODEMAP
# STACK-103: an edge says who puts a function in a table or an attribute. Who takes
# it out again is not known, so every place that may read the table is reported.
class _Kept:
    """The variables and attributes that hold functions of the project."""

    def __init__(
        self, names: _PythonNames, graph: Graph, texts: dict[str, SourceText]
    ) -> None:
        self._names = names
        self._texts = texts
        self._nodes = graph.nodes
        self._variables: dict[tuple[str, str], set[str]] = {}  # (path, name)
        self._attributes: dict[str, set[str]] = {}
        self._lost: dict[str, set[str]] = {}  # variables of a file not known
        self._in_class: dict[str, set[str]] = {}  # path -> names in class bodies
        self._functions = {
            node.name
            for node in graph.nodes.values()
            if node.file_path.endswith(_PY_EXTENSION)
        }
        self._views: dict[str, set[str]] | None = None
        self.members: dict[str, set[str]] = {}

    # ── where the functions go ───────────────────────────────────────
    def add(self, function: str, path: str, owner: str, info: dict[str, Any]) -> bool:
        """Note where a function is kept. False when its readers cannot be found."""
        for key in info.get("into", ()):
            self._keep(function, path, owner, key)
        calls = info.get("handed", ())
        return not info.get("open") and not any(self._is_ours(path, c) for c in calls)

    def _is_ours(self, path: str, call: list[Any]) -> bool:
        """True when code of the project may be given the function by this call."""
        name, target, exact, known = call
        if target:
            home = self._names.home(target, path, exact, known)
            if home and len(home[1]) < 2:
                return True  # a function, a class or a variable that is called
            if not home and not self._names.may_be_ours(target, exact):
                return False
        return name in self._functions

    def finish(self) -> None:
        """All functions are known: make the table of the attributes."""
        every = [
            *((name, functions) for (_, name), functions in self._variables.items()),
            *self._lost.items(),
        ]
        for name, functions in every:
            self.members.setdefault(name, set()).update(functions)
        self.members = {
            name: self.members.get(name, set()) | self._attributes.get(name, set())
            for name in {*self.members, *self._attributes}
        }

    def _keep(self, function: str, path: str, owner: str, key: Any) -> None:
        if isinstance(key, str) and key.startswith("."):
            self._attributes.setdefault(key[1:], set()).add(function)
            node = self._nodes.get(owner)
            if node and node.node_type in (NodeType.CLASS, NodeType.MODEL):
                self._in_class.setdefault(path, set()).add(key[1:])
            return
        if isinstance(key, str):
            start = [(path, key)]
        else:
            home = self._names.home(key[0], path, *key[1:])
            if not home and self._names.may_be_ours(key[0], key[1]):
                name = key[0].rpartition(".")[2]
                self._lost.setdefault(name, set()).add(function)
            start = [(home[0], home[1][0])] if home and len(home[1]) == 1 else []
        found, lost = self._names.same(start)
        for variable in found:
            self._variables.setdefault(variable, set()).add(function)
        for name in lost:
            self._lost.setdefault(name, set()).add(function)

    # ── who reads them ───────────────────────────────────────────────
    def seen_from(self, text: SourceText) -> "_KeptIn | None":
        """What a file can reach, None when nothing is kept."""
        if not self.members:
            return None
        if self._views is None:
            self._views = self._reachable()
        path = text.path
        if path not in self._names.records:
            # Not in the sources: its imports are read when it has one of the words
            self._texts.setdefault(path, text)
            words = {*self.members, *self._renamed}
            words.intersection_update(re.findall(r"\w+", text.text))
            file = self._file(path) if words else None
            if file:
                self._names.records[path] = record = file.names
                for local, last in _renamed(record):
                    words.update([local] if last in words else ())
                words = self._names_of(path, words)
            self._views[path] = words
        return _KeptIn(self, path, self._views.get(path, set()))

    def _reachable(self) -> dict[str, set[str]]:
        """``{path: names of the file that lead to something kept}``."""
        words = {name for _, name in self._variables} | set(self._lost)
        records = self._names.records
        renamed = [pair for record in records.values() for pair in _renamed(record)]
        more = True
        while more:
            found = {local for local, last in renamed if last in words} - words
            words |= found
            more = bool(found)
        self._renamed = words
        return {path: self._names_of(path, words) for path in records}

    def _names_of(self, path: str, words: set[str]) -> set[str]:
        record = self._names.records[path]
        names = {*record["imports"], *record["inner"], *record["variables"]}
        found = names & words if not record["stars"] else words
        return {
            name
            for name in found
            if name in record["inner"] or self.functions(path, name, IN_MODULE)
        } | self._in_class.get(path, set())

    def functions(self, path: str, name: str, what: Any) -> set[str]:
        """What a bare name of a file gives access to."""
        if what == IN_CLASS:
            return self._attributes.get(name, set())
        if what != IN_MODULE:  # imported inside a function
            home = self._names.home(what[0], path, *what[1:])
            if not home:
                if not self._names.may_be_ours(what[0], what[1]):
                    return set()
                return self.members.get(what[0].rpartition(".")[2], set())
            path, name = home[0], ".".join(home[1])
        found, lost = self._names.same([(path, name)])
        result: set[str] = set()
        for variable in found:
            result |= self._variables.get(variable, set())
            if variable[0] in self._names.records:
                record = self._names.records[variable[0]]
                if variable[1] in record["variables"]:
                    result |= self._lost.get(variable[1], set())
        for name in lost:
            result |= self.members.get(name, set())
        return result

    def member(self, path: str, owner: str, name: str) -> tuple[set[str], set[str]]:
        """``(functions in owner.name, more if owner is a variable of a function)``."""
        every = self.members.get(name, set())
        root, _, rest = owner.partition(".")
        if root in ("self", "cls") and not rest:
            return self._attributes.get(name, set()), set()
        record = self._names.records.get(path)
        if not record or not root:
            return every, set()
        imported = record["imports"].get(root) or record["inner"].get(root)
        if not imported:
            return every, set()
        target = f"{imported[0]}.{rest}" if rest else imported[0]
        home = self._names.home(target, path, *imported[1:])
        if not home or home[1]:
            return every, set()
        here = self.functions(home[0], name, IN_MODULE)
        return here, every - here

    def reads(self, path: str, wanted: set[str], lines: set[int]) -> list[Any]:
        file = self._file(path)
        if file:
            return file.reads(wanted, lines)
        # A file that cannot be parsed: any of the words may be a use
        return [(name, line, IN_MODULE, True) for name in wanted for line in lines]

    def _file(self, path: str) -> PythonFile | None:
        try:
            return PythonFile(self._texts[path].text, self._names.id_of(path))
        except (SyntaxError, ValueError):
            return None


class _KeptIn:
    """``_Kept`` as one file sees it, for ``find_mentions``."""

    def __init__(self, store: _Kept, path: str, names: set[str]) -> None:
        self._store = store
        self._path = path
        self.names = names  # words that may be one of the variables
        self.members = store.members  # {attribute: functions}

    def functions(self, name: str, what: Any) -> set[str]:
        return self._store.functions(self._path, name, what)

    def member(self, owner: str, name: str) -> tuple[set[str], set[str]]:
        return self._store.member(self._path, owner, name)

    def reads(self, wanted: set[str], lines: set[int]) -> list[Any]:
        return self._store.reads(self._path, wanted, lines)


def _renamed(record: dict[str, Any]) -> list[tuple[str, str]]:
    """``(name, name in its own file)`` of what a file imports with `as`."""
    every = [*record["imports"].items(), *record["inner"].items()]
    every += [(name, item) for name, found in record["maybe"].items() for item in found]
    pairs = [(name, item[0].rpartition(".")[2]) for name, item in every]
    return [(name, last) for name, last in pairs if name != last]


def _is_property(node: Node) -> bool:
    kinds = ("property", ".getter", ".setter", ".deleter")
    return any(name.endswith(kinds) for name in node.decorators)


def _module_stem(path: str) -> str:
    """``a/b`` for ``a/b.py`` and ``a/b/__init__.py``."""
    stem = _strip_extension(path)
    return stem[: -len("/__init__")] if stem.endswith("/__init__") else stem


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
