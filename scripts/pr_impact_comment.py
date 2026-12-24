#!/usr/bin/env python3
# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Write the "Codebase Map — PR Impact" comment of a pull request.

Called by .github/workflows/codebase-map-pr.yml. It compares the function map
of the base with the one of the pull request, and asks `impact` who depends on
each function that differs. Every input may be missing or broken: the comment
then says the risk is unknown and why. It says "Low" only when all changed code
but the tests was analyzed and nothing hints at an effect that was not counted.

Usage:
    python scripts/pr_impact_comment.py --files FILES --base BASE --head HEAD \\
        --out COMMENT

    FILES       output of `git diff --name-status -z -M BASE HEAD`
    BASE, HEAD  the project folder of each side, after `codebase-map generate`
    COMMENT     the Markdown file to write
"""

from __future__ import annotations

import argparse
import ast
import traceback
from collections import Counter
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from codebase_map.graph.query import QueryEngine

MARKER = "<!-- codebase-map-pr-bot -->"
GRAPH = Path("docs", "function-map", "graph.json")  # as codebase-map-self.yaml says

# The level goes by the number of functions and classes that were added, changed
# or removed, plus everything that depends on them within DEPTH steps
MEDIUM_FROM = 10
HIGH_ABOVE = 50
DEPTH = 3

HIGH = "🔴 High"
MEDIUM = "🟡 Medium"
LOW = "🟢 Low"
UNKNOWN = "❔ Unknown"
NO_CODE = "➖ No code changed"

# Folders that hold documents, and what counts as one there. Markdown elsewhere
# can be part of the product: the commands and skills in plugins/ are.
_DOCUMENT_DIRS = {"docs", "design-preview", "project", "specs"}
_DOCUMENTS = {".md", ".html", ".pdf", ".docx", ".xlsx", ".pptx"}
_DOCUMENTS |= {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}

_TESTS = "tests/"

_MAX_LISTED = 10


@dataclass
class Change:
    """One changed file; ``old_path`` is set when it was moved."""

    status: str  # the letter git gives: A, M, D, R...
    path: str
    old_path: str = ""

    @property
    def base_path(self) -> str:
        """Where the file was before, or "" for a new one."""
        return "" if self.status in ("A", "C") else self.old_path or self.path


@dataclass
class Assessment:
    """What the comment says."""

    risk: str
    reason: str = ""  # why there is no level, or what the level leaves out
    files: int | None = None  # None: the changed files are not known
    documents: int | None = None
    read: int | None = None  # None: which files the bot reads is not known
    not_read: list[str] = field(default_factory=list)
    changed: int | None = None  # None: not analyzed
    removed: int = 0
    affected: list[str] = field(default_factory=list)
    gaps: list[tuple[str, str]] = field(default_factory=list)  # (what, why)
    indirect: bool = False  # uses of the affected functions may be missing


# ─────────────────────────────────────────────────────────────────────
# Inputs — each returns None when it cannot be used
# ─────────────────────────────────────────────────────────────────────
def load_changes(path: Path) -> list[Change] | None:
    """Parse the NUL-separated output of ``git diff --name-status -z``."""
    try:
        parts = path.read_bytes().decode("utf-8", errors="replace").split("\0")
    except OSError:
        return None
    changes: list[Change] = []
    fields = iter(parts[:-1])  # the output ends with a NUL
    try:
        for status in fields:
            letter = status[:1]
            old_path = next(fields) if letter in ("R", "C") else ""
            # a copy leaves the old file in place
            moved_from = old_path if letter == "R" else ""
            changes.append(Change(letter, next(fields), moved_from))
    except StopIteration:
        return None
    return changes


@dataclass
class Side:
    """The project before or after the pull request."""

    root: Path
    engine: QueryEngine

    @property
    def nodes(self) -> dict[str, Any]:
        return self.engine.graph.nodes

    @property
    def files(self) -> dict[str, Any]:
        """The files the map was built from."""
        return self.engine.graph.metadata["files"]

    @cached_property
    def modules(self) -> dict[str, str]:
        """{module id: file}: an import of a function is listed under its module."""
        modules: dict[str, str] = {}
        for path in self.files:
            dotted = ".".join(PurePosixPath(path).with_suffix("").parts)
            modules[dotted] = path
            modules[dotted.removesuffix(".__init__")] = path
        return modules

    @cached_property
    def names(self) -> set[str]:
        """Every name used in the files of the map."""
        sources = (read_source(self.root / path) for path in self.files)
        return {name for source in sources if source for name in source.names}

    def source(self, path: str) -> Source | None:
        return read_source(self.root / path) if path in self.files else None


def load_side(root: Path) -> Side | None:
    """The project in ``root``; None when its map is missing, broken or empty."""
    path = root / GRAPH
    if not path.is_file():
        return None
    try:
        # Imported here because the pull request may have broken the package
        from codebase_map.graph.query import QueryEngine

        side = Side(root, QueryEngine.from_json(path))
        usable = side.nodes and side.files
    except Exception:  # noqa: BLE001 — whatever is wrong, the risk is unknown
        traceback.print_exc()
        return None
    return side if usable else None


# ─────────────────────────────────────────────────────────────────────
# What a file does outside its functions, which the map does not say
# ─────────────────────────────────────────────────────────────────────
@dataclass
class Source:
    """A Python file, without its comments and docstrings."""

    code: str  # all of it, to see whether anything that runs differs
    imports: dict[str, str]  # {name in this file: what it stands for}
    top: list[str]  # the other statements outside functions and classes
    constants: dict[str, str]  # {statement in ``top``: the name it only defines}
    decorators: dict[str, str]  # {function or class: its decorators}
    names: set[str]  # every name the file uses


@lru_cache(maxsize=None)
def read_source(path: Path) -> Source | None:
    """Parse a file; None when it is not Python that can be parsed."""
    try:
        tree = ast.parse(path.read_bytes())
    except (OSError, SyntaxError, ValueError):
        return None
    source = Source("", {}, [], {}, {}, set())
    definitions = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, *definitions)) and ast.get_docstring(node):
            node.body = node.body[1:]
        if isinstance(node, ast.Name):
            source.names.add(node.id)
        elif isinstance(node, ast.Attribute):
            source.names.add(node.attr)
        elif isinstance(node, ast.alias):
            source.names.update(node.name.split("."))
    source.code = ast.dump(tree)
    for node in tree.body:
        text = ast.dump(node)
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            origin = ""
            if isinstance(node, ast.ImportFrom):
                origin = "." * node.level + (node.module or "") + ":"
            for alias in node.names:
                name = alias.asname or alias.name.split(".")[0]
                key = f"* {origin}" if alias.name == "*" else name
                source.imports[key] = origin + alias.name
        elif isinstance(node, definitions):
            source.decorators[node.name] = str(
                [ast.dump(d) for d in node.decorator_list]
            )
        else:
            source.top.append(text)
            targets = getattr(node, "targets", None) or [getattr(node, "target", None)]
            if (
                isinstance(node, (ast.Assign, ast.AnnAssign))
                and len(targets) == 1
                and isinstance(targets[0], ast.Name)
                and not any(isinstance(part, ast.Call) for part in ast.walk(node))
            ):
                source.constants[text] = targets[0].id
    return source


def _outside_functions(old: Source, new: Source) -> str:
    """What changed outside functions that code which looks the same can feel."""
    added = [text for text in new.top if text not in old.top]
    if (
        [text for text in new.top if text in old.top] != old.top  # or in another order
        # A new constant matters only to code that names it, which is new too
        or any(new.constants.get(text, "") in {"", *old.names} for text in added)
        or any(new.decorators.get(k, v) != v for k, v in old.decorators.items())
    ):
        return "code outside functions changed, and uses of it are not counted"
    if any(new.imports.get(name) != what for name, what in old.imports.items()):
        return "an import was replaced or dropped"
    if any(
        name.startswith("*") or name in old.names
        for name in new.imports.keys() - old.imports.keys()
    ):
        return "a new import may change what a name stands for"
    return ""


# ─────────────────────────────────────────────────────────────────────
# Assessment
# ─────────────────────────────────────────────────────────────────────
def is_document(path: str) -> bool:
    file = PurePosixPath(path)
    if file.name == "README.md" or (len(file.parts) == 1 and file.suffix == ".md"):
        return True
    return file.parts[0] in _DOCUMENT_DIRS and file.suffix.lower() in _DOCUMENTS


def risk_level(count: int) -> str:
    if count > HIGH_ABOVE:
        return HIGH
    return MEDIUM if count >= MEDIUM_FROM else LOW


def assess(
    changes: list[Change] | None, base: Side | None, head: Side | None
) -> Assessment:
    """Decide what can be said about the risk of a pull request."""
    if changes is None:
        return Assessment(UNKNOWN, "the list of changed files could not be read")

    code = [
        change
        for change in changes
        if not all(is_document(p) for p in (change.path, change.old_path) if p)
    ]
    result = Assessment(UNKNOWN, files=len(changes))
    result.documents = len(changes) - len(code)
    if not code:
        result.risk = NO_CODE
        result.reason = "only documents" if changes else "the pull request is empty"
        result.read = 0
        return result
    if base is None or head is None:
        side = "this pull request" if head is None else "the base branch"
        result.reason = f"there is no usable function map of {side}"
        return result

    read = [
        change
        for change in code
        if change.path in head.files or change.base_path in base.files
    ]
    result.read = len(read)
    result.not_read = [change.path for change in code if change not in read]
    if not read:
        result.reason = "the bot reads none of the changed files"
        return result
    _count(result, read, base, head)

    level = risk_level(result.changed + result.removed + len(result.affected))
    if level == HIGH:
        # Nothing the count misses could change the level
        result.gaps = []
        result.indirect = False
    elif result.gaps or any(not path.startswith(_TESTS) for path in result.not_read):
        # The count is a minimum. It cannot show that the risk is low.
        result.reason = "part of the effect could not be counted"
        if level == LOW:
            return result
        level += " or higher"
    else:
        left_out = ["tests"] if result.not_read else []
        left_out += ["some indirect uses"] if result.indirect else []
        if left_out:
            result.reason = f"not counting {' and '.join(left_out)}"
    result.risk = level
    return result


def _count(result: Assessment, read: list[Change], base: Side, head: Side) -> None:
    """Fill in what differs between the two maps and who depends on it."""
    before, after = base.nodes, head.nodes
    changed = [n for i, n in after.items() if _body(n) != _body(before.get(i))]
    removed = [n for i, n in before.items() if i not in after]
    result.changed, result.removed = len(changed), len(removed)

    affected: set[str] = set()
    importers: set[str] = set()
    with_affected: set[str] = set()  # files that have an affected function
    doubts: list[tuple[str, str]] = []
    for side, nodes in ((head, changed), (base, removed)):
        for node in nodes:
            match = side.engine.impact_report(node.id, depth=DEPTH).matches[0]
            for item in match.affected:
                user = side.nodes.get(item)
                if user:
                    affected.add(item)
                    with_affected.add(user.file_path)
                else:
                    importers.add(side.modules.get(item, item))
            affected.update(match.module_level)
            result.indirect |= bool(match.open_ends)
            unlinked = match.mentions["total"] or match.through_family
            if side is base and _still_used(node, head):
                doubts.append((node.id, "removed, but its name is still in use"))
            elif match.status == "unknown" or unlinked:
                doubts.append((node.id, "may have users the bot cannot see"))
    # An import is a use of its own only where no function was found to use it
    affected |= importers - with_affected
    affected -= {node.id for node in (*changed, *removed)}
    result.affected = sorted(affected)

    seen = {node.file_path for node in (*changed, *removed)}
    for change in read:
        why = _gap(change, base, head, seen)
        if why:
            result.gaps.append((change.path, why))
    result.gaps += doubts


def _still_used(removed: Any, head: Side) -> bool:
    """Whether some code still names a function that is gone."""
    if any(edge.target == removed.id for edge in head.engine.graph.edges):
        return True
    if all(node.name != removed.name for node in head.nodes.values()):
        return removed.name in head.names
    # Another function has that name. Elsewhere the name can mean that one, but
    # the file the function was in has to import it.
    own = head.source(removed.file_path)
    return bool(own and removed.name in own.names - own.imports.keys())


def _gap(change: Change, base: Side, head: Side, seen: set[str]) -> str:
    """Why the functions that differ are not all that changed in this file."""
    old, new = base.source(change.base_path), head.source(change.path)
    if (change.base_path in base.files and not old) or (
        change.path in head.files and not new
    ):
        return "could not be parsed"
    if old and (new is None or change.old_path):
        return "removed or moved, so uses of its constants are not counted"
    if old and new:
        if old.code == new.code:
            return ""  # only comments or docstrings differ
        why = _outside_functions(old, new)
        if why:
            return why
    if change.path not in seen and (old or (new and new.top)):
        return "no function or class in it changed, so the effect is not known"
    return ""


def _body(node: Any) -> Any:
    return node and node.metadata.get("body_hash", "")


# ─────────────────────────────────────────────────────────────────────
# Comment
# ─────────────────────────────────────────────────────────────────────
def render(result: Assessment) -> str:
    """The comment, in Markdown."""
    risk = f"{result.risk}: {result.reason}" if result.reason else result.risk
    rows = [("Risk", risk), ("Changed files", _files_cell(result))]
    if result.changed is not None:
        changed = f"{result.changed} added or changed, {result.removed} removed"
        rows.append(("Functions and classes", changed))
        rows.append(("Depend on them", str(len(result.affected))))
    lines = [MARKER, "## 🗺️ Codebase Map — PR Impact", ""]
    lines += ["| Metric | Value |", "|--------|-------|"]
    lines += [f"| {name} | {value} |" for name, value in rows]
    if result.gaps:
        gaps = [f"{_code(what)}: {why}" for what, why in result.gaps]
        lines += ["", "**What the count may miss:**", *_bullets(gaps)]
    if result.not_read:
        folders = Counter(_folder(path) for path in result.not_read).most_common()
        items = [f"{_code(name)}: {count}" for name, count in folders]
        lines += ["", "**Files the bot does not read:**", *_bullets(items)]
    if result.affected:
        names = [_code(name) for name in result.affected]
        lines += ["", "**Depend on the changed code:**", *_bullets(names)]
    if result.changed is not None:
        lines += [
            "",
            "Risk counts the functions and classes this PR adds, changes or removes,"
            f" plus everything that depends on them within {DEPTH} steps: under"
            f" {MEDIUM_FROM} is Low, {MEDIUM_FROM} to {HIGH_ABOVE} is Medium, over"
            f" {HIGH_ABOVE} is High.",
        ]
    lines += ["", "_Auto-generated by `codebase-map` (CM-S2-09)._", ""]
    return "\n".join(lines)


def _files_cell(result: Assessment) -> str:
    if result.files is None:
        return "not known"
    if result.documents is None:
        return str(result.files)
    parts = []
    if result.read is not None:
        parts.append(f"read by the bot: {result.read}")
        parts.append(f"not read: {len(result.not_read)}")
    parts.append(f"documents: {result.documents}")
    return f"{result.files} ({', '.join(parts)})"


def _folder(path: str) -> str:
    top, slash, _ = path.partition("/")
    return top + slash


def _bullets(items: list[str]) -> list[str]:
    lines = [f"- {item}" for item in items[:_MAX_LISTED]]
    if len(items) > _MAX_LISTED:
        lines.append(f"- and {len(items) - _MAX_LISTED} more")
    return lines


def _code(text: str) -> str:
    """Show a name from the pull request as code, on one line."""
    return "`" + " ".join(text.replace("`", "'").split()) + "`"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    for name in ("--files", "--base", "--head", "--out"):
        parser.add_argument(name, type=Path, required=True)
    args = parser.parse_args(argv)
    changes = load_changes(args.files)
    try:
        result = assess(changes, load_side(args.base), load_side(args.head))
    except Exception:  # noqa: BLE001 — a pull request can break `impact` itself
        traceback.print_exc()
        files = None if changes is None else len(changes)
        result = Assessment(UNKNOWN, "the analysis failed", files=files)
    args.out.write_text(render(result), encoding="utf-8")
    print(f"{result.risk} {result.reason}".rstrip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
