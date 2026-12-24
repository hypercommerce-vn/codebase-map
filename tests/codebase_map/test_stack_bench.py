# HC-AI | ticket: FDD-TOOL-CODEMAP
"""STACK-101: what CBM reads from the sample app of each stack must not move.

``tests/stacks/baseline.json`` names what CBM misses or gets wrong. The lists
are compared as sets, so a new miss fails and so does an unrecorded gain.
"""

from __future__ import annotations

from inspect import signature

import pytest

from codebase_map import cli
from codebase_map.graph.models import Edge, EdgeType, Graph, LayerType, Node, NodeType
from codebase_map.graph.query import QueryEngine
from tests.stacks import scoring

APPS = scoring.app_names()


@pytest.mark.parametrize("app", APPS)
def test_stack_matches_baseline(app: str) -> None:
    baseline = scoring.load_baseline()
    assert (
        app in baseline
    ), f"{app}: chưa có trong baseline.json, chạy `{scoring.UPDATE_COMMAND}`"
    changes = scoring.describe_changes(app, baseline[app], scoring.score_app(app))
    if changes:
        pytest.fail(
            "Khả năng đọc stack đã thay đổi so với tests/stacks/baseline.json.\n"
            + "\n".join(changes)
            + "\nNếu mức TĂNG hoặc thay đổi này là chủ ý, cập nhật baseline bằng: "
            + f"`{scoring.UPDATE_COMMAND}`",
            pytrace=False,
        )


def test_impact_follows_callers_three_steps() -> None:
    # No sample app has a true caller three steps away that CBM finds today, so
    # a shorter depth would only look like fewer extra callers there.
    graph = Graph()
    for name in "abcde":
        graph.add_node(
            Node(name, name, NodeType.FUNCTION, LayerType.UNKNOWN, "x", "x.py", 1)
        )
    for caller, callee in ("ba", "cb", "dc", "ed"):
        graph.add_edge(Edge(caller, callee, EdgeType.CALLS))
    report = scoring.ask_impact(QueryEngine(graph), "a")
    assert scoring.affected_by(report.matches[0]) == {"b", "c", "d"}


def test_impact_command_asks_for_three_steps_by_default() -> None:
    assert cli.build_parser().parse_args(["impact", "x"]).depth == 3
    assert signature(QueryEngine.impact).parameters["depth"].default == 3
    assert signature(QueryEngine.impact_report).parameters["depth"].default == 3


# HC-AI | ticket: FDD-TOOL-CODEMAP
@pytest.mark.parametrize("app", APPS)
def test_impact_never_says_none_found_for_a_function_that_has_a_caller(
    app: str,
) -> None:
    # Not a matter for the baseline: this list has to stay empty (STACK-102).
    assert scoring.score_app(app).lists["false_safe"] == []


def test_baseline_lists_exactly_the_sample_apps() -> None:
    assert sorted(scoring.load_baseline()) == APPS


@pytest.mark.parametrize("app", APPS)
def test_expected_answers_are_consistent(app: str) -> None:
    expected = scoring.load_expected(app)
    functions = set(expected["functions"])
    calls = [scoring.split_call(c) for c in expected["calls"]]
    assert all(len(pair) == 2 for pair in calls)
    for key in ("functions", "calls"):
        assert len(set(expected[key])) == len(expected[key]), f"{app}: trùng {key}"

    # Every "file:name" the answers use must be a listed function.
    named = [end for pair in calls for end in pair]
    named += [end for link in expected["links"] for end in link]
    named += [source for source, _table in expected["tables"]]
    named.append(expected["core"])
    unknown = {
        n
        for n in named
        if ":" in n and not n.endswith((":@module", ":<module>")) and n not in functions
    }
    assert not unknown, f"{app}: không có trong functions: {sorted(unknown)}"

    referenced = named + expected["functions"] + expected["screens"]
    files = {n.rpartition(":")[0] if ":" in n else n for n in referenced}
    absent = {f for f in files if not (scoring.FIXTURES_DIR / app / f).is_file()}
    assert not absent, f"{app}: tệp không có thật: {sorted(absent)}"
