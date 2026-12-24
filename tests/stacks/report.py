# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Print the stack bench as a table; ``--update`` rewrites the baseline."""

from __future__ import annotations

import argparse
import json

from tests.stacks import scoring

# Columns shown as "right/expected": title -> (kind of total, list of misses).
_FOUND = {
    "hàm": ("functions", "missing_functions"),
    "lời gọi": ("calls", "missing_calls"),
    "gọi từ mô-đun": ("module_calls", "missing_module_calls"),
    "API": ("endpoints", "missing_endpoints"),
    "liên kết": ("links", "missing_links"),
    "bảng": ("tables", "missing_tables"),
}
# Columns shown as plain counts of list entries.
_COUNTS = {
    "API thừa": ("fp_endpoints",),
    "nơi gọi thiếu/thừa": ("impact_missing", "impact_extra"),
    "tra tên lệch": ("name_lookup_differs",),
    "node/cạnh sai": ("fp_nodes", "fp_edges"),
}


def _row(name: str, scores: list[scoring.Score]) -> list[str]:
    def total(kind: str) -> int:
        return sum(s.totals[kind] for s in scores)

    def size(metric: str) -> int:
        return sum(len(s.lists[metric]) for s in scores)

    states = [sum(s.impact[k] for s in scores) for k in scoring.IMPACT_STATES]
    return [
        name,
        *(f"{total(t) - size(m)}/{total(t)}" for t, m in _FOUND.values()),
        "/".join(str(n) for n in states),
        f"{size('false_safe')}/{total('impact')}",
        str(size("silent_partial")),
        f"{size('needless_unknown')}/{total('uncalled')}",
        *("/".join(str(size(m)) for m in ms) for ms in _COUNTS.values()),
    ]


def format_table(results: dict[str, scoring.Score]) -> str:
    header = ["app", *_FOUND, "impact đủ/phần/trật/chưa biết/an toàn sai"]
    header += ["báo an toàn sai", "thiếu mà im", "chưa biết thừa"]
    rows = [header + list(_COUNTS)]
    rows += [_row(name, [score]) for name, score in results.items()]
    rows.append(_row(f"TỔNG ({len(results)} app)", list(results.values())))
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return "\n".join(
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip()
        for row in rows
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.stacks.report")
    parser.add_argument(
        "--update", action="store_true", help="ghi kết quả hiện tại vào baseline.json"
    )
    args = parser.parse_args(argv)

    results = {n: scoring.score_app(n) for n in scoring.app_names()}
    print(format_table(results))
    if args.update:
        baseline = {name: score.as_baseline() for name, score in results.items()}
        text = json.dumps(baseline, indent=2, ensure_ascii=False) + "\n"
        scoring.BASELINE_PATH.write_text(text, encoding="utf-8")
        print(f"Đã ghi {scoring.BASELINE_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
