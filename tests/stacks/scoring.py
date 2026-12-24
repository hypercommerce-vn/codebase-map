# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Score CBM on the sample apps under ``fixtures/`` (STACK-101).

Each app has hand-written answers in ``expected.json``. They are written from
the source of the app, never from what CBM returns:

* ``functions``: ``file:name`` of every function, component or class.
* ``calls``: ``file:caller>file:callee`` between those. All of these count: a
  function calling a function, a component using a component in JSX or in a
  template, a function passed as a value, and a function registered as a
  handler (route table, ``onClick``, ``onclick``, template event) where the
  code names it. ``<module>`` stands for top-level code. A decorator that
  registers the function it sits on names no caller, so it adds no call.
* ``endpoints``: ``[method, path]`` of every HTTP API.
* ``links``: ``[caller, handler]`` pairs that cross a process boundary: screen
  to API, screen form to server action, or page to the loader that feeds it.
  For desktop apps (Electron IPC, Tauri ``invoke``) it is the UI function to
  the command handler it reaches; the bridge in between is not a call.
  ``handler`` is ``file:name``, or just the file when the handler has no name.
* ``tables``: ``[file or file:name, table]`` for code that reads or writes it.

The expected impact of a function is its callers up to three steps away,
following ``calls`` and ``links``.

``impact`` is asked by name, as a user types it (STACK-102). It is a *false
safe* when it answers ``none_found`` for a function that has a caller: the one
mistake that tells someone to go ahead when they should not. ``unknown`` is not
a mistake but has a price, so both kinds are listed: ``impact_unknown`` for
functions that have a caller, ``needless_unknown`` for those that have none.
``silent_partial`` is the list that leaves out a caller and does not say that it
may be incomplete; ``impact_wrong`` names the functions whose real callers are
all left out.

Every number in the baseline is a list of names (what is missing or wrong), so
trading one mistake for another is seen. Everything runs in this process and
nothing is written into the app folder.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from codebase_map.config import Config
from codebase_map.graph.api_catalog import APICatalog
from codebase_map.graph.builder import GraphBuilder
from codebase_map.graph.impact import (
    AFFECTED,
    NONE_FOUND,
    UNKNOWN,
    ImpactReport,
    NodeImpact,
)
from codebase_map.graph.query import QueryEngine
from codebase_map.parsers.python_parser import PythonParser
from codebase_map.parsers.typescript_parser import TypeScriptParser

STACKS_DIR = Path(__file__).resolve().parent
FIXTURES_DIR = STACKS_DIR / "fixtures"
BASELINE_PATH = STACKS_DIR / "baseline.json"
UPDATE_COMMAND = "python -m tests.stacks.report --update"

# The lists kept in the baseline. An item in a list is something CBM gets wrong,
# so a new item is a regression and a vanished item is a gain.
LISTS = (
    "missing_functions",
    "missing_calls",
    "missing_module_calls",
    "missing_endpoints",
    "fp_endpoints",
    "missing_links",
    "missing_tables",
    "impact_missing",  # "function <- caller impact does not report"
    "impact_extra",  # "function <- caller impact reports but should not"
    "impact_no_node",
    "impact_unknown",  # has a caller, and ``impact`` says it cannot tell
    "impact_wrong",  # ``impact`` lists something, but no caller it should
    "silent_partial",  # leaves out a caller without a warning
    "false_safe",  # has a caller, and ``impact`` says none was found
    "needless_unknown",  # has no caller, and ``impact`` says it cannot tell
    "name_lookup_differs",  # ``impact <name>`` leaves out or replaces it
    "fp_nodes",
    "fp_edges",
)

# "wrong" is an answer of only wrong callers, or about another function
IMPACT_STATES = ("full", "partial", "wrong", "unknown", "false_safe")

_SYMBOL_EDGES = ("calls", "instantiates", "inherits")
_ANSWER_DEPTH = 3  # how far the answers follow callers
_IMPACT_DEPTH = 3  # depth asked of ``impact``

Key = tuple[str, str]  # (file, function name); "@module" for top-level code
Pair = tuple[Key, Key]  # (caller, callee)


@dataclass
class Score:
    """What one app scores."""

    totals: dict[str, int]  # size of each set of answers
    lists: dict[str, list[str]]  # one entry per name in ``LISTS``
    impact: dict[str, int]  # functions per state of ``IMPACT_STATES``

    def as_baseline(self) -> dict:
        return {"totals": self.totals, **self.lists}


def app_names() -> list[str]:
    return sorted(p.name for p in FIXTURES_DIR.iterdir() if p.is_dir())


def load_expected(name: str) -> dict:
    path = FIXTURES_DIR / name / "expected.json"
    return json.loads(path.read_text(encoding="utf-8"))


def load_baseline() -> dict[str, dict]:
    return json.loads(BASELINE_PATH.read_text(encoding="utf-8"))


def ask_impact(engine: QueryEngine, query: str) -> ImpactReport:
    """What the ``impact`` command answers for a node id or a name."""
    return engine.impact_report(query, depth=_IMPACT_DEPTH)


def affected_by(match: NodeImpact) -> set[str]:
    """The ids of the affected functions, and the paths of files whose
    top-level code is affected."""
    return {*match.affected, *match.module_level}


def split_call(text: str) -> list[str]:
    """Split ``caller>callee``; ``<module>`` holds a ">" so it is renamed."""
    return text.replace("<module>", "@module").split(">")


def _key(text: str) -> Key:
    path, _, name = text.replace("<module>", "@module").rpartition(":")
    return path, name


def _label(key: Key) -> str:
    return ":".join(key)


def _arrow(pair: Pair) -> str:
    return f"{_label(pair[0])}>{_label(pair[1])}"


def _callers(callee: Key, relations: set[Pair]) -> set[Key]:
    """Expected impact of ``callee``: its callers up to the answer depth."""
    seen: set[Key] = set()
    frontier = {callee}
    for _ in range(_ANSWER_DEPTH):
        frontier = {a for a, b in relations if b in frontier} - seen - {callee}
        seen |= frontier
    return seen


def _module_keys(app_dir: Path, config: Config) -> dict[str, Key]:
    """Map module ids (the ends of import and top-level edges) to their file."""
    base = next((s.base_module for s in config.sources if s.language == "python"), "")
    keys: dict[str, Key] = {}
    for parser, base_module in ((PythonParser(), base), (TypeScriptParser(), "")):
        for suffix in parser.supported_extensions():
            for path in app_dir.rglob(f"*{suffix}"):
                rel = path.relative_to(app_dir)
                module = parser.module_id(rel, base_module)
                keys[module] = (rel.as_posix(), "@module")
    return keys


def score_app(name: str) -> Score:
    app_dir = FIXTURES_DIR / name
    expected = load_expected(name)
    config = Config.from_file(app_dir / "codebase-map.yaml")
    graph = GraphBuilder(config, use_cache=False).build()

    nodes = graph.nodes
    keys: dict[str, Key] = {i: (n.file_path, n.name) for i, n in nodes.items()}
    modules = _module_keys(app_dir, config)
    ends: dict[str, Key] = {**modules, **keys}

    symbol_edges = [e for e in graph.edges if e.edge_type.value in _SYMBOL_EDGES]
    resolved = {
        (keys[e.source], keys[e.target])
        for e in symbol_edges
        if e.source in keys and e.target in keys
    }
    # Calls made by top-level code: an edge from the module, or the file metadata.
    module_pairs = {
        (modules[e.source], keys[e.target])
        for e in symbol_edges
        if e.source not in keys and e.source in modules and e.target in keys
    }
    for path, info in (graph.metadata.get("files") or {}).items():
        module_pairs |= {
            ((path, "@module"), keys[t]) for t in info.get("calls", []) if t in keys
        }

    functions = {_key(f) for f in expected["functions"]}
    calls = {tuple(map(_key, split_call(c))) for c in expected["calls"]}
    module_calls = {pair for pair in calls if pair[0][1] == "@module"}
    function_calls = calls - module_calls

    def path_of(path: str) -> str:
        return path.rstrip("/") or "/"

    want_eps = {(method, path_of(path)) for method, path in expected["endpoints"]}
    got_eps = {
        (e.http_method, path_of(e.path)) for e in APICatalog.from_graph(graph).endpoints
    }

    # A link is found through an edge of any type. A named handler must be that
    # function; a handler given as a file accepts anything in the file.
    any_pairs = module_pairs | {
        (ends[e.source], ends[e.target])
        for e in graph.edges
        if e.source in ends and e.target in ends
    }
    missing_links: list[str] = []
    link_pairs: set[Pair] = set()  # pairs of CBM that answer a link
    link_relations: set[Pair] = set()  # the links as caller -> callee
    for source_text, handler_text in expected["links"]:
        source = _key(source_text)
        named = ":" in handler_text
        handler = _key(handler_text) if named else (handler_text, "@module")
        matched = {
            (a, b)
            for a, b in any_pairs
            if a == source and (b == handler if named else b[0] == handler[0])
        }
        link_pairs |= matched
        link_relations.add((source, handler))
        if not matched:
            missing_links.append(f"{source_text}>{handler_text}")

    # CBM has no table node: an edge to a model named like the table counts.
    missing_tables = []
    for source_text, table in expected["tables"]:
        path, symbol = _key(source_text) if ":" in source_text else (source_text, None)
        if not any(
            e.source in keys
            and keys[e.source][0] == path
            and symbol in (None, keys[e.source][1])
            and e.target in nodes
            and nodes[e.target].node_type.value == "model"
            and nodes[e.target].name.lower() + "s" == table
            for e in symbol_edges
        ):
            missing_tables.append(f"{source_text}>{table}")

    engine = QueryEngine(graph)
    ids = {key: node_id for node_id, key in keys.items()}
    callers = {**ends, **{path: (path, "@module") for path, _ in modules.values()}}
    relations = calls | link_relations
    measured = sorted({b for _, b in relations if b[1] != "@module"})
    impact = dict.fromkeys(IMPACT_STATES, 0)
    unknown: list[str] = []
    false_safe: list[str] = []
    wrong: list[str] = []
    silent: list[str] = []
    impact_missing: list[str] = []
    impact_extra: list[str] = []
    no_node: list[str] = []
    name_differs: list[str] = []
    for callee in measured:
        want = _callers(callee, relations)
        by_name = ask_impact(engine, callee[1])
        # The part of the answer that is about this function, when there is one
        match = next((m for m in by_name.matches if m.node.id == ids.get(callee)), None)
        raw = affected_by(match) if match else set()
        got = {callers.get(i, ("?", i)) for i in raw}
        missing = want - got
        impact_missing += [f"{_label(callee)} <- {_label(c)}" for c in missing]
        extra = got - want - {callee}
        impact_extra += [f"{_label(callee)} <- {_label(c)}" for c in extra]
        if callee not in ids:
            no_node.append(_label(callee))
        if by_name.matches if callee not in ids else match is None:
            name_differs.append(_label(callee))
        # With several functions of that name the answer is read one by one, so
        # a "none found" next to an "affected" is a false safe as well.
        if NONE_FOUND in (by_name.status, match.status if match else UNKNOWN):
            false_safe.append(_label(callee))
            impact["false_safe"] += 1
        elif by_name.status == UNKNOWN or (match and match.status == UNKNOWN):
            unknown.append(_label(callee))
            impact["unknown"] += 1
        elif not missing:
            impact["full"] += 1
        else:
            impact["partial" if want & got else "wrong"] += 1
            if not want & got:
                wrong.append(_label(callee))
            if not by_name.may_be_incomplete:
                silent.append(_label(callee))
    uncalled = sorted(functions - set(measured))
    needless = [
        _label(key)
        for key in uncalled
        if ask_impact(engine, key[1]).status not in (AFFECTED, NONE_FOUND)
    ]

    # Nested functions are linked to their parent on purpose.
    nested = {
        (keys.get(e.source), keys.get(e.target))
        for e in symbol_edges
        if e.metadata.get("via") == "nested"
    }
    node_pairs = module_pairs | {
        (keys[e.source], keys[e.target])
        for e in graph.edges
        if e.source in keys and e.target in keys
    }
    found = set(keys.values())

    lists = {
        "missing_functions": map(_label, functions - found),
        "missing_calls": map(_arrow, function_calls - resolved),
        "missing_module_calls": map(_arrow, module_calls - module_pairs),
        "missing_endpoints": (f"{m} {p}" for m, p in want_eps - got_eps),
        "fp_endpoints": (f"{m} {p}" for m, p in got_eps - want_eps),
        "missing_links": missing_links,
        "missing_tables": missing_tables,
        "impact_missing": impact_missing,
        "impact_extra": impact_extra,
        "impact_no_node": no_node,
        "impact_unknown": unknown,
        "impact_wrong": wrong,
        "silent_partial": silent,
        "false_safe": false_safe,
        "needless_unknown": needless,
        "name_lookup_differs": name_differs,
        "fp_nodes": map(_label, found - functions),
        "fp_edges": map(_arrow, node_pairs - calls - nested - link_pairs),
    }
    totals = {
        "functions": len(functions),
        "calls": len(function_calls),
        "module_calls": len(module_calls),
        "endpoints": len(want_eps),
        "links": len(expected["links"]),
        "tables": len(expected["tables"]),
        "impact": len(measured),
        "uncalled": len(uncalled),
    }
    return Score(totals, {k: sorted(lists[k]) for k in LISTS}, impact)


def describe_changes(name: str, old: dict, new: Score) -> list[str]:
    """Lines telling how ``name`` differs from its baseline; empty when equal."""
    lines = []
    for kind, total in new.totals.items():
        before = old.get("totals", {}).get(kind)
        if before != total:
            lines.append(f"{name}: đáp án ĐỔI, số {kind} {before} -> {total}")
    for metric in LISTS:
        before_set = set(old.get(metric, []))
        after_set = set(new.lists[metric])
        for title, items in (
            ("TỤT, mới hỏng", after_set - before_set),
            ("TĂNG (tốt hơn), mới đúng", before_set - after_set),
        ):
            if items:
                lines.append(f"{name}: {metric}: {title} ({len(items)}):")
                lines += [f"    {item}" for item in sorted(items)]
    return lines
