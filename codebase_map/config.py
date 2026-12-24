# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Configuration loader — reads codebase-map.yaml (or .json) from a project root.

A config file is optional: ``Config.auto_detect`` builds one by looking at the
files in the project. PyYAML is only needed to read YAML config files.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from codebase_map.parsers.html_parser import HTML_EXTENSIONS, has_page_scripts

# HC-AI | ticket: FDD-TOOL-CODEMAP
# VIBE-101: PyYAML is optional so the package can run from source on a machine
# where nothing was installed. Only YAML config files need it.
try:
    import yaml
except ModuleNotFoundError:  # pragma: no cover - exercised through monkeypatch
    yaml = None  # type: ignore[assignment]

# VIBE-101: Directory names never scanned in auto-detect mode. They are matched
# against whole path segments, so "out" skips ``out/`` but not ``layout/``.
DEFAULT_EXCLUDE_DIRS: tuple[str, ...] = (
    ".git",
    "node_modules",
    ".next",
    ".nuxt",
    ".svelte-kit",
    "dist",
    "build",
    "out",
    "coverage",
    ".venv",
    "venv",
    "__pycache__",
    "site-packages",
    ".codebase-map-cache",
    ".turbo",
    ".vercel",
    ".cache",
    ".pytest_cache",
    ".mypy_cache",
    ".tox",
)

# Language -> file extensions used to recognise it during auto-detect.
_LANGUAGE_EXTENSIONS: dict[str, tuple[str, ...]] = {
    "python": (".py",),
    "typescript": (".ts", ".tsx", ".js", ".jsx"),
    "html": HTML_EXTENSIONS,
}

# Generated files that would only add noise to an auto-detected graph.
_AUTO_EXCLUDE: dict[str, tuple[str, ...]] = {
    "python": (),
    "typescript": (".min.js", ".d.ts"),
}


@dataclass
class SourceConfig:
    path: str
    language: str = "python"
    exclude: list[str] = field(default_factory=list)
    base_module: str = ""  # e.g. "app" for Python import resolution
    # VIBE-101: directory names skipped entirely (exact path-segment match).
    exclude_dirs: list[str] = field(default_factory=list)


@dataclass
class OutputConfig:
    dir: str = "docs/function-map"
    formats: list[str] = field(default_factory=lambda: ["json", "html"])


@dataclass
class GraphConfig:
    depth: int = 3
    group_by: str = "module"


@dataclass
class Config:
    project: str = "my-project"
    sources: list[SourceConfig] = field(default_factory=list)
    output: OutputConfig = field(default_factory=OutputConfig)
    graph: GraphConfig = field(default_factory=GraphConfig)
    project_root: Path = field(default_factory=lambda: Path.cwd())
    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # CM-S3-04: Business flows mapping {flow_name: [glob/regex patterns]}
    flows: dict[str, list[str]] = field(default_factory=dict)
    # CM-S4-01: Domain overrides {domain_name: [fnmatch patterns]}, matched on
    # the node's file path or node id.
    # Lets a project define its own business domains instead of relying on the
    # built-in path-segment list in the parsers. First match (insertion order) wins.
    domains: dict[str, list[str]] = field(default_factory=dict)

    @classmethod
    def from_file(cls, path: str | Path) -> Config:
        """Load config from a YAML or JSON file (chosen by the file extension)."""
        config_path = Path(path)
        if not config_path.exists():
            raise FileNotFoundError(f"Config not found: {config_path}")

        if config_path.suffix.lower() == ".json":
            with open(config_path, encoding="utf-8") as f:
                raw: dict[str, Any] = json.load(f) or {}
        else:
            if yaml is None:
                raise RuntimeError(
                    f"PyYAML is not installed, so {config_path} cannot be read. "
                    "Install it with `pip install pyyaml`, use a .json config, "
                    "or run without a config file to auto-detect the sources."
                )
            with open(config_path, encoding="utf-8") as f:
                raw = yaml.safe_load(f) or {}

        return cls.from_dict(raw, config_path.parent)

    @classmethod
    def from_yaml(cls, path: str | Path) -> Config:
        """Load config from a file. Kept for backwards compatibility."""
        return cls.from_file(path)

    @classmethod
    def from_dict(cls, raw: dict[str, Any], project_root: str | Path) -> Config:
        """Build a config from already-parsed data."""
        sources = [
            SourceConfig(
                path=s["path"],
                language=s.get("language", "python"),
                exclude=s.get("exclude", []),
                base_module=s.get("base_module", ""),
                exclude_dirs=s.get("exclude_dirs", []),
            )
            for s in raw.get("sources", [])
        ]

        output_raw = raw.get("output", {})
        output = OutputConfig(
            dir=output_raw.get("dir", "docs/function-map"),
            formats=output_raw.get("formats", ["json", "html"]),
        )

        graph_raw = raw.get("graph", {})
        graph = GraphConfig(
            depth=graph_raw.get("depth", 3),
            group_by=graph_raw.get("group_by", "module"),
        )

        # HC-AI | ticket: FDD-TOOL-CODEMAP
        # CM-S3-04: Parse flows section — {name: [patterns]}
        flows = _parse_pattern_map(raw.get("flows"))
        # CM-S4-01: Parse domains section — same shape as flows
        domains = _parse_pattern_map(raw.get("domains"))

        return cls(
            project=raw.get("project", "my-project"),
            sources=sources,
            output=output,
            graph=graph,
            project_root=Path(project_root),
            flows=flows,
            domains=domains,
        )

    @classmethod
    def default(cls, project_root: str | Path = ".") -> Config:
        """Create default config for quick start."""
        root = Path(project_root)
        return cls(
            project=root.name,
            sources=[
                SourceConfig(
                    path=".",
                    language="python",
                    exclude=["__pycache__", ".venv", "migrations"],
                )
            ],
            output=OutputConfig(),
            graph=GraphConfig(),
            project_root=root,
        )

    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # VIBE-101: zero-config mode. Looks at the files under ``project_root`` and
    # returns one source per language found, skipping dependency and build
    # folders. ``sources`` is empty when no supported file exists.
    @classmethod
    def auto_detect(cls, project_root: str | Path = ".") -> Config:
        """Build a config by inspecting the project instead of reading a file."""
        root = Path(project_root)
        sources = [
            SourceConfig(
                path=".",
                language=language,
                exclude=list(_AUTO_EXCLUDE.get(language, ())),
                exclude_dirs=list(DEFAULT_EXCLUDE_DIRS),
            )
            for language in detect_languages(root)
        ]
        return cls(
            project=root.resolve().name,
            sources=sources,
            output=OutputConfig(),
            graph=GraphConfig(),
            project_root=root,
        )


def detect_languages(root: Path) -> list[str]:
    """Return the supported languages that have at least one file under root."""
    found: set[str] = set()
    for path in _project_files(root):
        for language, extensions in _LANGUAGE_EXTENSIONS.items():
            if language not in found and path.name.endswith(extensions):
                if not path.name.endswith(_AUTO_EXCLUDE.get(language, ())):
                    found.add(language)
        if found >= {"python", "typescript"}:
            break
    # HC-AI | ticket: FDD-TOOL-CODEMAP
    # Pages count only in a folder without other code (a single-page tool), so
    # the map of a Python or TypeScript project does not depend on its HTML.
    # `generate` says so when that leaves scripts out (``has_unmapped_pages``).
    if found != {"html"}:
        found.discard("html")
    return [language for language in _LANGUAGE_EXTENSIONS if language in found]


def has_unmapped_pages(config: Config) -> bool:
    """True when an auto-detected config leaves out scripts inside HTML pages."""
    if any(source.language == "html" for source in config.sources):
        return False
    return any(
        path.name.endswith(HTML_EXTENSIONS) and has_page_scripts(path)
        for path in _project_files(config.project_root)
    )


def pages_config_text(config: Config) -> str:
    """JSON config for the auto-detected sources plus the project's HTML pages.

    Every source is listed because a config file replaces auto-detection. JSON,
    because YAML needs PyYAML and zero-config mode runs without it.
    """
    pages = SourceConfig(".", language="html", exclude_dirs=[*DEFAULT_EXCLUDE_DIRS])
    sources = [
        {
            "path": source.path,
            "language": source.language,
            "exclude": source.exclude,
            "exclude_dirs": source.exclude_dirs,
        }
        for source in [*config.sources, pages]
    ]
    rows = ",\n".join(f"  {json.dumps(row, ensure_ascii=False)}" for row in sources)
    project = json.dumps(config.project, ensure_ascii=False)
    return f'{{"project": {project}, "sources": [\n{rows}\n]}}'


def _project_files(root: Path) -> Iterator[Path]:
    """Files under ``root``, without dependency and build folders."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in DEFAULT_EXCLUDE_DIRS]
        for filename in filenames:
            yield Path(dirpath) / filename


def _parse_pattern_map(raw: Any) -> dict[str, list[str]]:
    """Normalise ``{name: [patterns]}`` / ``{name: "pattern"}`` sections."""
    parsed: dict[str, list[str]] = {}
    for name, patterns in (raw or {}).items():
        if isinstance(patterns, list):
            parsed[str(name)] = [str(p) for p in patterns]
        elif isinstance(patterns, str):
            parsed[str(name)] = [patterns]
    return parsed
