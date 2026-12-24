#!/usr/bin/env python3
# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Write the "Codebase Map — PR Impact" comment of a pull request.

Called by .github/workflows/codebase-map-pr.yml. It compares the function map
of the base with the one of the pull request, and asks `impact` who depends on
each function that differs. Every input may be missing or broken: the comment
then says the risk is unknown and why. It never says "Low" about code the bot
did not analyze.

Usage:
    python scripts/pr_impact_comment.py --files FILES --base BASE --head HEAD \\
        --out COMMENT

    FILES       output of `git diff --name-status -z -M BASE HEAD`
    BASE, HEAD  graph.json of each side, from `codebase-map generate`
    COMMENT     the Markdown file to write
"""

from __future__ import annotations

import argparse
import traceback
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from codebase_map.graph.query import QueryEngine

MARKER = "<!-- codebase-map-pr-bot -->"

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


def load_map(path: Path) -> QueryEngine | None:
    """A function map; None when it is missing, broken or empty."""
    if not path.is_file():
        return None
    try:
        # Imported here because the pull request may have broken the package
        from codebase_map.graph.query import QueryEngine

        engine = QueryEngine.from_json(path)
        usable = engine.graph.nodes and engine.graph.metadata["files"]
    except Exception:  # noqa: BLE001 — whatever is wrong, the risk is unknown
        traceback.print_exc()
        return None
    return engine if usable else None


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
    changes: list[Change] | None, base: QueryEngine | None, head: QueryEngine | None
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
        if change.path in _files(head) or change.base_path in _files(base)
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
    elif result.gaps:
        # The count is a minimum. It cannot show that the risk is low.
        result.reason = "part of the effect could not be counted"
        if level == LOW:
            return result
        level += " or higher"
    else:
        left_out = ["files the bot does not read"] if result.not_read else []
        left_out += ["some indirect uses"] if result.indirect else []
        if left_out:
            result.reason = f"not counting {' and '.join(left_out)}"
    result.risk = level
    return result


def _count(
    result: Assessment, read: list[Change], base: QueryEngine, head: QueryEngine
) -> None:
    """Fill in what differs between the two maps and who depends on it."""
    before, after = base.graph.nodes, head.graph.nodes
    changed = [n for i, n in after.items() if _body(n) != _body(before.get(i))]
    removed = [n for i, n in before.items() if i not in after]
    result.changed, result.removed = len(changed), len(removed)

    affected: set[str] = set()
    importers: set[str] = set()
    with_affected: set[str] = set()  # files that have an affected function
    doubts: list[tuple[str, str]] = []
    for engine, nodes in ((head, changed), (base, removed)):
        modules = _modules(engine)
        for node in nodes:
            match = engine.impact_report(node.id, depth=DEPTH).matches[0]
            for item in match.affected:
                user = engine.graph.nodes.get(item)
                if user:
                    affected.add(item)
                    with_affected.add(user.file_path)
                else:
                    importers.add(modules.get(item, item))
            affected.update(match.module_level)
            result.indirect |= bool(match.open_ends)
            unlinked = match.mentions["total"] or match.through_family
            if match.status == "unknown" or unlinked:
                doubts.append((node.id, "may have users the bot cannot see"))
    for node in removed:
        users = base.impact_report(node.id, depth=1).matches[0].affected
        if any(i in after and _body(after[i]) == _body(before.get(i)) for i in users):
            doubts.append((node.id, "removed, but code that did not change uses it"))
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


def _gap(change: Change, base: QueryEngine, head: QueryEngine, seen: set[str]) -> str:
    """Why the functions that differ are not all that changed in this file."""
    old = _files(base).get(change.base_path)
    new = _files(head).get(change.path) if change.status != "D" else None
    if any(
        path in (engine.graph.metadata.get("unread") or {})
        for engine, path in ((base, change.base_path), (head, change.path))
        if path in _files(engine)
    ):
        return "could not be parsed"
    if old and (new is None or change.old_path):
        return "removed or moved, so uses of its constants are not counted"
    if old and new:
        if old["module_hash"] != new["module_hash"]:
            return "lines outside functions changed, and uses of them are not counted"
        # The functions that use the name may look the same and do another thing
        if _imports(base, change.base_path) - _imports(head, change.path):
            return "an import was replaced or dropped"
    if not {change.path, change.base_path} & seen:
        return "no function or class in it changed, so the effect is not known"
    return ""


def _files(engine: QueryEngine) -> dict[str, dict[str, Any]]:
    """The files the map was built from."""
    return engine.graph.metadata["files"]


def _imports(engine: QueryEngine, path: str) -> set[str]:
    """What the top of a file imports, by full name."""
    modules = _modules(engine)
    return {
        edge.target
        for edge in engine.graph.edges
        if edge.edge_type.value == "imports" and modules.get(edge.source) == path
    }


def _body(node: Any) -> Any:
    return node and node.metadata.get("body_hash", "")


def _modules(engine: QueryEngine) -> dict[str, str]:
    """{module id: file}: an import of a function is listed under its module."""
    modules: dict[str, str] = {}
    for path in _files(engine):
        dotted = ".".join(PurePosixPath(path).with_suffix("").parts)
        modules[dotted] = path
        modules[dotted.removesuffix(".__init__")] = path
    return modules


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
        result = assess(changes, load_map(args.base), load_map(args.head))
    except Exception:  # noqa: BLE001 — a pull request can break `impact` itself
        traceback.print_exc()
        files = None if changes is None else len(changes)
        result = Assessment(UNKNOWN, "the analysis failed", files=files)
    args.out.write_text(render(result), encoding="utf-8")
    print(f"{result.risk} {result.reason}".rstrip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
