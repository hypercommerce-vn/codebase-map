# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Redo the v0 group (trailer query) and strictly re-verify A, B, Cursor, Replit."""
import collections, json, os, random, re, sys, threading
from concurrent.futures import ThreadPoolExecutor

D = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, D)
import collect as C  # noqa: E402

C.CORE_CAP = C.usage["core"] + 400

V0_Q = '"Co-authored-by: v0"'
V0_RX = re.compile(r"(?im)^\s*co-authored-by:\s*v0\b[^<\n]*<\s*"
                   r"(it\+v0agent@vercel\.com|(\d+\+)?v0\[bot\]@users\.noreply\.github\.com)\s*>")
RX = {
    "A_claude": re.compile(r"(?im)^\s*co-authored-by:\s*claude\b[^<\n]*<[^>\n]*@anthropic\.com>"),
    "C_cursor": re.compile(r"(?im)^\s*co-authored-by:\s*cursor\b[^<\n]*<\s*cursoragent@cursor\.com\s*>"),
    "C_replit": re.compile(r"(?im)^\s*replit-commit-author:\s*agent\s*$"),
    "C_v0": V0_RX,
}


def strict(g, item):
    if g == "B_lovable":
        return (item.get("author") or {}).get("login") == "lovable-dev[bot]"
    return bool(RX[g].search(item["commit"]["message"]))


def redo_v0():
    st = C.load("v0.json", {"pages": {}})
    for rng in ("2026-12-01..2026-12-11", "2026-12-12..2026-12-22"):
        for page in range(1, 11):
            key = f"{rng}#{page}"
            if key not in st["pages"]:
                r = C.search("search/commits", [
                    ("q", f"{V0_Q} committer-date:{rng}"), ("per_page", "100"),
                    ("sort", "committer-date"), ("order", "asc"), ("page", str(page))])
                if "error" in r:
                    C.log("v0", key, "error", r["error"])
                    break
                st["pages"][key] = {
                    "total": r["total_count"], "n": len(r["items"]),
                    "match": sum(strict("C_v0", i) for i in r["items"]),
                    "repos": [[i["repository"]["full_name"], i["repository"]["fork"],
                               strict("C_v0", i)] for i in r["items"]]}
                C.save("v0.json", st)
                C.log("v0", key, "total", r["total_count"], "n", len(r["items"]))
            if page * 100 >= min(1000, st["pages"][key]["total"]):
                break
    repos = {}
    for p in st["pages"].values():
        for name, fork, ok in p["repos"]:
            if ok:
                repos[name] = fork
    pool = sorted(n for n, f in repos.items() if not f)
    random.Random(f"{C.SEED}-pick-C_v0-trailer").shuffle(pool)
    owners, picked = collections.Counter(), []
    for n in pool:
        o = n.split("/")[0].lower()
        if owners[o] < 2 and len(picked) < 100:
            owners[o] += 1
            picked.append(n)
    sample = C.load("sample.json", {})
    sample["C_v0"] = {"unique": len(repos), "forks": sum(repos.values()), "repos": picked}
    C.save("sample.json", sample)
    search = C.load("search.json", {})
    totals = {k.split("#")[0]: p["total"] for k, p in st["pages"].items()}
    search["C_v0"] = {"query": V0_Q, "total": sum(totals.values()), "period": "01-22",
                      "probe": [], "windows": st["pages"]}
    C.save("search.json", search)
    C.log("v0 unique", len(repos), "owners-capped picked", len(picked))
    return picked


def fetch_new(names):
    C.stage_meta()
    with open(C.P("repos.jsonl")) as f:
        done = {json.loads(line)["repo"] for line in f}
    todo = [n for n in names if n not in done]
    C.log("v0 fetch", len(todo))
    with ThreadPoolExecutor(2) as ex, open(C.P("repos.jsonl"), "a") as out:
        for i, rec in enumerate(ex.map(C.fetch_repo, todo)):
            if rec:
                out.write(json.dumps(rec) + "\n")
                out.flush()
            if i % 25 == 0:
                C.log("v0 fetch", i, "core", C.usage["core"])
    C.log("v0 fetch done, core", C.usage["core"])


def reverify():
    search = C.load("search.json", {})
    res = C.load("verify.json", {})
    for g in ("B_lovable", "C_cursor", "C_replit", "A_claude"):
        st, out = search[g], res.setdefault(g, {})
        keys = sorted(st["windows"])
        if g == "A_claude":
            keys = random.Random(C.SEED).sample(keys, 10)
        for w in keys:
            if w in out:
                continue
            r = C.search("search/commits", [
                ("q", f"{st['query']} committer-date:{w}"), ("per_page", "100"),
                ("sort", "committer-date"), ("order", "asc"), ("page", "1")])
            if "error" in r:
                C.log("verify", g, w, "error", r["error"])
                continue
            flags = [strict(g, i) for i in r["items"]]
            out[w] = {"items": len(flags), "strict": sum(flags),
                      "repos": [[i["repository"]["full_name"], ok]
                                for i, ok in zip(r["items"], flags)]}
            C.save("verify.json", res)
            C.log("verify", g, len(out), "/", len(keys), sum(flags), "/", len(flags))


picked = redo_v0()
t = threading.Thread(target=fetch_new, args=(picked,))
t.start()
# fetch_new runs stage_meta (search) first; wait so two threads never search at once
while not all(n in C.load("meta.json", {}) for n in picked):
    C.time.sleep(5)
reverify()
t.join()
C.save("usage.json", C.usage)
C.log("VERIFY DONE", C.usage)
