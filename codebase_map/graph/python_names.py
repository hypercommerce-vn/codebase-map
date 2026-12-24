# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Which function a name in a Python file stands for (STACK-103).

The builder matches calls by the end of an id. A function that is handed on
(`Depends(get_db)`) is found here instead, by following the imports, because a link
to the wrong function would be taken for a fact.
"""

from __future__ import annotations

import posixpath
import re
from typing import Any

from codebase_map.graph.mentions import SourceText
from codebase_map.graph.models import Edge, Graph, Node
from codebase_map.parsers.python_values import STDLIB

_MAX_DEPTH = 5  # longer chains of re-exports are not followed


def _posix(path: str) -> str:
    return path.replace("\\", "/")


def _module_stem(path: str) -> str:
    """``a/b`` for ``a/b.py`` and ``a/b/__init__.py``."""
    stem = path[: -len(".py")]
    return stem[: -len("/__init__")] if stem.endswith("/__init__") else stem


class PythonNames:
    """Follow imports, re-exports and `load = cache(_load)` to one function."""

    def __init__(
        self,
        graph: Graph,
        modules: dict[str, str],
        shared_ids: set[str],
        found: list[tuple[str, Edge]],
        texts: dict[str, SourceText],
        unread: tuple[dict[str, Any], list[SourceText], set[str]],
    ) -> None:
        self._texts = texts
        self._others = unread[1]
        self._modules = {k: v for k, v in modules.items() if k not in shared_ids}
        self._words = {word for name in modules for word in name.split(".")}
        self._words |= unread[2]
        self._methods: dict[str, bool] = {}  # what ``_defines`` said
        self._paths = set(modules.values())
        self._by_stem: dict[str, list[str]] = {}
        for path in sorted(self._paths):
            stem = _module_stem(path)
            self._by_stem.setdefault(posixpath.basename(stem), []).append(path)
        self._found: dict[tuple, str | None] = {}  # what ``find`` said
        self._located: dict[tuple[str, str, bool], str | None] = {}
        self._records: dict[str, dict[str, Any]] = {}
        self._ids: dict[str, str] = {}  # path -> module id
        self._imports: dict[str, dict[str, tuple[bool, int]]] = {}
        self._hidden: set[tuple[str, str]] = set()
        # (path, name) -> what one assignment makes it of: [(target, is, how)]
        self._given: dict[tuple[str, str], list[tuple[str, list[Any], str]]] = {}
        self._unsure: set[tuple[str, str]] = set()
        for path, edge in found:
            info = edge.metadata
            if info["via"] == "names":
                self._records[path] = info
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
        key = (target, path, exact, known, called, depth)
        if key not in self._found:
            home = self._home(target, path, exact, known)
            found = self._member(*home, called, depth) if home and home[1] else None
            self._found[key] = found
        return self._found[key]

    def _home(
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

    def _binds(self, path: str, name: str, seen: set[str] | None = None) -> bool:
        """True when a file gives ``name`` a value, or may do so.

        A module `__getattr__` makes the names it knows, which stand in the file as
        strings.
        """
        seen = set() if seen is None else seen  # files that import * of each other
        record = self._records.get(path)
        if record is None or path in seen:
            return False
        seen.add(path)
        if name in record["imports"] or name in record["variables"]:
            return True
        if (path, name) in self._declared or (path, name) in self._unsure:
            return True
        text = self._texts[path].text if (path, "__getattr__") in self._declared else ""
        if f'"{name}"' in text or f"'{name}'" in text:
            return True
        for star in record["stars"]:
            home = self._home(star[0], path, *star[1:])
            if not home or home[1]:
                return True
            listed = self._records.get(home[0], {}).get("exports")
            if listed is None or name in listed:
                if self._binds(home[0], name, seen):
                    return True
        return False

    def keeps(self, user: list[Any] | None) -> bool:
        """True when what uses a function (``_ValueUses._user``) may keep it.

        A package from elsewhere does not. It is one when no module of the project
        has a name like it: a `queue.py` next to a script comes before the one of
        Python.
        """
        if not user:
            return user is None
        target, known = user
        if not known:
            return self._defines(target)
        return bool(self._words.intersection(target.split(".")[:known]))

    def _defines(self, name: str) -> bool:
        """True when a Python file makes a function or method of this name.

        Not all of them are in the graph, so this looks at the text: `def sort`,
        `sort = order`, `self.sort = order` and `setattr(Grid, "sort", order)`.
        """
        if name not in self._methods:
            pattern = re.compile(
                rf"def\s+{name}\b|(?:^[ \t]*|\.){name}\s*(?::[^=\n]+)?=(?!=)"
                rf"|setattr\([^)\n]*[\"']{name}[\"']",
                re.MULTILINE,
            )
            self._methods[name] = any(
                pattern.search(text.text)
                for text in (*self._texts.values(), *self._others)
                if text.path.endswith(".py")
            )
        return self._methods[name]

    def called(self, path: str, edge: Edge, caller: Node | None) -> str | None:
        """The function behind a call that `_resolve_python_calls` left open."""
        if path not in self._records or (edge.source, edge.target) in self._hidden:
            return None
        root, _, rest = edge.target.partition(".")
        if root in ("self", "cls"):
            owner = caller.parent_class.rpartition(".")[2] if caller else ""
            return self._made_of(path, f"{owner}.{rest}", True, 0)
        if path not in self._imports:
            record = self._records[path]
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
        if found or depth >= _MAX_DEPTH:
            return found
        if (path, name) in self._given:
            return self._made_of(path, name, called, depth)
        imported = self._records.get(path, {}).get("imports", {}).get(rest[0])
        if not imported:
            return None
        target = ".".join([imported[0], *rest[1:]])
        return self.find(target, path, *imported[1:], called, depth + 1)

    def _made_of(self, path: str, name: str, called: bool, depth: int) -> str | None:
        """The one function that a name is given, by itself or in a wrapper."""
        if depth >= _MAX_DEPTH:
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
            near = f"{folder}/".startswith(root)
            (found if near else others).add(path)
        # `src/app/db.py` for `app.db` in a test; one word alone says too little
        return found or (others if rest else set())

    def _stands_in(self, path: str, package: str) -> bool:
        """True for a `redis.py` that itself imports the package `redis`."""
        record = self._records.get(path)
        if record is None:
            return False
        names = {*record["imports"], *record["variables"]}
        inner = [what for name, what in record["inner"].items() if name not in names]
        return any(
            not exact and target.split(".")[0] == package
            for target, exact, _known in (*record["imports"].values(), *inner)
        )
