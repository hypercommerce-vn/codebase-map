# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Chạy CBM (MAIN, VIBE) trên 14 fixture và chấm so với expected.json. Ghi results.json."""
import json, os, shutil, subprocess, sys
from pathlib import Path

BENCH = Path(__file__).resolve().parent
SRC = {
    "MAIN": os.environ["CBM_MAIN"],
    "VIBE": os.environ["CBM_VIBE"],
}
ORDER = ["nextjs-supabase", "vite-react-supabase", "expo-supabase", "react-fastapi", "express-react",
         "streamlit", "nuxt", "sveltekit", "flutter-firebase", "swiftui", "laravel", "html-js",
         "django", "tanstack-start"]


def env(ver):
    return dict(os.environ, PYTHONPATH=SRC[ver], PYTHONDONTWRITEBYTECODE="1")


def run(ver, cwd, *args):
    p = subprocess.run([sys.executable, *args], cwd=cwd, env=env(ver), capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr


def cli(ver, cwd, *args):
    return run(ver, cwd, "-m", "codebase_map", *args)


def key(s):
    f, _, n = s.rpartition(":")
    return (f, n)


def closure(callee, calls, depth=3):
    seen, frontier = set(), {callee}
    for _ in range(depth):
        nxt = {a for a, b in calls if b in frontier} - seen - {callee}
        seen |= nxt
        frontier = nxt
    return seen


def work(ver, name, keep_config=True):
    d = BENCH / "runs" / (ver if keep_config else ver + "-zeroconf") / name
    if d.exists():
        shutil.rmtree(d)
    shutil.copytree(BENCH / "fixtures" / name, d, ignore=shutil.ignore_patterns("expected.json"))
    if not keep_config:
        (d / "codebase-map.yaml").unlink()
    return d


def score(ver, name):
    exp = json.loads((BENCH / "fixtures" / name / "expected.json").read_text())
    d = work(ver, name)
    rc, out = cli(ver, d, "generate", "-c", "codebase-map.yaml", "--no-cache")
    gpath = d / "cbm-out" / "graph.json"
    g = json.loads(gpath.read_text())
    nodes = {n["id"]: n for n in g["nodes"]}
    nk = {i: (n["file"], n["name"]) for i, n in nodes.items()}
    r = {"generate_rc": rc, "generate_output": out, "nodes": len(nodes), "edges": len(g["edges"])}

    funcs = [key(s) for s in exp["functions"]]
    found = set(nk.values())
    r["func_total"] = len(funcs)
    r["func_found"] = sum(f in found for f in funcs)
    r["func_missing"] = [":".join(f) for f in funcs if f not in found]
    r["fp_nodes"] = sorted(":".join(k) for k in found - set(funcs))

    calls = [tuple(key(x) for x in c.replace("<module>", "@module").split(">")) for c in exp["calls"]]
    sym = [e for e in g["edges"] if e["type"] in ("calls", "instantiates", "inherits")]
    resolved = {(nk.get(e["source"]), nk.get(e["target"])) for e in sym if e["source"] in nk and e["target"] in nk}
    dangling = {(nk[e["source"]], e["target"].split(".")[-1]) for e in sym
                if e["source"] in nk and e["target"] not in nk}
    mod_calls = {}
    for f, info in (g.get("metadata", {}).get("files") or {}).items():
        mod_calls[f] = [nk[t] for t in info.get("calls", []) if t in nk]
    ok, dang, meta_only, miss = [], [], [], []
    for a, b in calls:
        label = f"{':'.join(a)}>{':'.join(b)}"
        if (a, b) in resolved:
            ok.append(label)
        elif a[1] == "@module" and b in mod_calls.get(a[0], []):
            meta_only.append(label)
        elif (a, b[1]) in dangling:
            dang.append(label)
        else:
            miss.append(label)
    r.update(call_total=len(calls), call_ok=len(ok), call_dangling=len(dang),
             call_file_level_only=len(meta_only), call_missing=miss, call_dangling_list=dang)
    nested = {(nk.get(e["source"]), nk.get(e["target"])) for e in sym if e.get("metadata", {}).get("via") == "nested"}
    r["fp_edges"] = sorted(f"{':'.join(a)}>{':'.join(b)}" for a, b in resolved - set(calls) - nested)
    r["edges_to_non_node"] = sum(1 for e in sym if e["target"] not in nodes)
    r["edges_symbol_total"] = len(sym)

    # endpoint
    rc2, cat = cli(ver, d, "api-catalog", "-f", str(gpath), "--format", "json")
    try:
        eps = json.loads(cat[cat.index("{"):])["endpoints"]
    except Exception:
        eps = []
    norm = lambda p: p.rstrip("/") or "/"
    want = {(m, norm(p)) for m, p in exp["endpoints"]}
    got = {(e["http_method"], norm(e["path"])) for e in eps}
    r.update(ep_total=len(want), ep_exact=len(want & got), ep_catalog=[f"{e['http_method']} {e['path']} <- {e['file']}:{e['handler']}" for e in eps],
             route_nodes=[f"{n['file']}:{n['name']}" for n in nodes.values() if n["type"] == "route"])

    # liên kết màn hình/fetch -> handler, mã -> bảng
    link_hit = []
    for a, b in exp["links"]:
        a = key(a)
        bf = b if ":" not in b else key(b)[0]
        hit = any(nk.get(e["source"]) == a and nk.get(e["target"], ("", ""))[0] == bf for e in sym)
        link_hit.append(hit)
    r.update(link_total=len(exp["links"]), link_ok=sum(link_hit))
    # CBM không có node "bảng": chỉ tính khi có cạnh từ đúng hàm tới node type=model khớp tên bảng
    tab_hit = []
    for a, t in exp["tables"]:
        a = key(a) if ":" in a else (a, None)
        tab_hit.append(any(e["source"] in nk and nk[e["source"]][0] == a[0] and a[1] in (None, nk[e["source"]][1])
                           and nodes.get(e["target"], {}).get("type") == "model"
                           and nodes[e["target"]]["name"].lower() + "s" == t for e in sym))
    r.update(table_total=len(exp["tables"]), table_ok=sum(tab_hit))
    r["call_ok_via_nested"] = sum((a, b) in nested for a, b in calls)
    r["ep_method_recognized"] = min(len(eps), len(want))

    # impact trên mọi hàm có nơi gọi
    by_key = {v: i for i, v in nk.items()}
    callees = sorted({b for _, b in calls})
    ids = [by_key[c] for c in callees if c in by_key]
    helper = ("import json,sys;from codebase_map.graph.query import QueryEngine as Q;"
              "e=Q.from_json(sys.argv[1]);print(json.dumps({i:e.impact(i) for i in json.loads(sys.argv[2])}))")
    _, o = run(ver, d, "-c", helper, str(gpath), json.dumps(ids))
    imp = json.loads(o)
    detail = []
    for c in callees:
        want_c = closure(c, calls)
        if c not in by_key:
            status, got_c = "false_safe_no_node", set()
        else:
            # impact còn trả về id mô-đun (qua cạnh imports): quy về (tệp, @module)
            mods = {}
            for p in (BENCH / "fixtures" / name).rglob("*"):
                if p.suffix in (".py", ".ts", ".tsx", ".js", ".jsx"):
                    rel = p.relative_to(BENCH / "fixtures" / name)
                    mid = ".".join(rel.with_suffix("").parts)
                    if name == "react-fastapi" and p.suffix == ".py":
                        mid = mid[mid.index("app"):]
                    mods[mid] = (rel.as_posix(), "@module")
            got_c = {nk.get(x) or mods.get(x) for x in imp[by_key[c]]} - {None}
            hit = want_c & got_c
            status = "full" if hit == want_c else ("partial" if hit else "false_safe")
        detail.append(dict(fn=":".join(c), status=status, expected=sorted(":".join(x) for x in want_c),
                           got=sorted(":".join(x) for x in got_c)))
    r["impact"] = detail
    core = key(exp["core"])
    _, o = cli(ver, d, "impact", core[1], "-f", str(gpath))
    r["core_impact_cli"] = o.strip()

    # zero-config
    z = work(ver, name, keep_config=False)
    rcz, oz = cli(ver, z, "generate", "--no-cache")
    r["zeroconf"] = {"rc": rcz, "output": oz.strip()}
    zg = z / "docs" / "function-map" / "graph.json"
    r["zeroconf"]["nodes"] = len(json.loads(zg.read_text())["nodes"]) if zg.exists() else None
    return r


if __name__ == "__main__":
    res = {}
    for ver in SRC:
        _, o = run(ver, str(BENCH), "-c", "import codebase_map;print(codebase_map.__file__)")
        res[ver] = {"module_file": o.strip(), "fx": {n: score(ver, n) for n in ORDER}}
    out = BENCH / (sys.argv[1] if len(sys.argv) > 1 else "results.json")
    out.write_text(json.dumps(res, indent=1, ensure_ascii=False))

    for ver in res:
        print(ver, res[ver]["module_file"])
        print("fixture | func | calls ok/dang/filelvl/total | ep exact/catalog/total | link | table | impact full/partial/false_safe/nonode | nodes edges nonnode_edges fpN fpE")
        tot = {}
        for n, r in res[ver]["fx"].items():
            s = [x["status"] for x in r["impact"]]
            c = [s.count(k) for k in ("full", "partial", "false_safe", "false_safe_no_node")]
            row = [r["func_found"], r["func_total"], r["call_ok"], r["call_dangling"], r["call_file_level_only"], r["call_total"],
                   r["ep_exact"], len(r["ep_catalog"]), r["ep_total"], r["link_ok"], r["link_total"], r["table_ok"], r["table_total"], *c]
            tot = [a + b for a, b in zip(tot, row)] if tot else row
            print(f"{n} | {row[0]}/{row[1]} | {row[2]}/{row[3]}/{row[4]}/{row[5]} | {row[6]}/{row[7]}/{row[8]} | {row[9]}/{row[10]} | {row[11]}/{row[12]} | {c} | {r['nodes']} {r['edges']} {r['edges_to_non_node']} {len(r['fp_nodes'])} {len(r['fp_edges'])}")
        print("TOTAL", tot)
