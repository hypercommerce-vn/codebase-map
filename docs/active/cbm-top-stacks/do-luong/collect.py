# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Collect public repos with AI traces (GET only). Resumable."""
import json, os, random, re, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

D = os.path.dirname(os.path.abspath(__file__))
P = lambda n: os.path.join(D, n)
SEED = 20261223
CORE_CAP = 2950
lock = threading.Lock()
last_search = [0.0]


def load(n, default):
    try:
        with open(P(n)) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(n, obj):
    with open(P(n + ".tmp"), "w") as f:
        json.dump(obj, f)
    os.replace(P(n + ".tmp"), P(n))


usage = load("usage.json", {"core": 0, "search": 0, "secondary_hits": 0})


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def gh(path, params=(), raw=False):
    cmd = ["gh", "api", "-i", "-X", "GET", path]
    for k, v in params:
        cmd += ["-f", f"{k}={v}"]
    if raw:
        cmd += ["-H", "Accept: application/vnd.github.raw+json"]
    r = subprocess.run(cmd, capture_output=True, timeout=120)
    out = r.stdout.decode("utf-8", "replace")
    m = re.search(r"\r?\n\r?\n", out)
    head, body = (out[: m.start()], out[m.end():]) if m else (out, "")
    st = re.match(r"HTTP/\S+ (\d+)", head)
    hdr = {}
    for line in head.splitlines()[1:]:
        k, _, v = line.partition(":")
        hdr[k.lower().strip()] = v.strip()
    return (int(st.group(1)) if st else 0), hdr, body


def backoff(status, hdr, body):
    """Seconds to wait if rate limited, else None."""
    if status not in (403, 429) or "rate limit" not in body.lower():
        return None
    if hdr.get("retry-after"):
        return int(hdr["retry-after"]) + 2
    if hdr.get("x-ratelimit-remaining") == "0":
        return max(5, int(hdr["x-ratelimit-reset"]) - time.time() + 3)
    return 90


def search(path, params):
    for attempt in range(15):
        time.sleep(max(0, last_search[0] + 18 - time.time()))
        status, hdr, body = gh(path, params)
        last_search[0] = time.time()
        usage["search"] += 1
        w = backoff(status, hdr, body)
        if w is not None:
            usage["secondary_hits"] += 1
            w = w + 30 * min(attempt, 6)
            log("search rate limited, wait", int(w))
            time.sleep(w)
            continue
        save("usage.json", usage)
        if status == 200:
            return json.loads(body)
        if status >= 500 or status == 0:
            time.sleep(20)
            continue
        return {"error": status}
    raise SystemExit("search: too many retries")


def core(path, raw=False):
    for attempt in range(8):
        with lock:
            if usage["core"] >= CORE_CAP:
                return -1, ""
            usage["core"] += 1
        status, hdr, body = gh(path, raw=raw)
        w = backoff(status, hdr, body)
        if w is not None:
            log("core rate limited, wait", int(w))
            time.sleep(w)
            continue
        rem = hdr.get("x-ratelimit-remaining")
        if rem and int(rem) < 300:
            w = max(5, int(hdr["x-ratelimit-reset"]) - time.time() + 3)
            log("shared core quota low, wait", int(w))
            time.sleep(w)
        if status >= 500 or status == 0:
            time.sleep(10)
            continue
        return status, body
    return 0, ""


START = datetime(2026, 12, 1, tzinfo=timezone.utc)
PERIOD = "2026-12-01..2026-12-21"
SPAN = 21 * 86400


def windows(rng, n, length):
    days = []
    while len(days) < n:
        days += rng.sample(range(21), min(21, n - len(days)))
    hours = [int((i + rng.random()) * 24 / n) % 24 for i in range(n)]
    rng.shuffle(hours)
    out = []
    for d, h in zip(days, hours):
        dur = length(rng)
        sec = rng.randrange(0, 3600)
        a = START + timedelta(days=d, hours=h, seconds=sec)
        b = a + timedelta(seconds=dur)
        f = "%Y-%m-%dT%H:%M:%SZ"
        out.append(f"{a.strftime(f)}..{b.strftime(f)}")
    return out


def matches(item, check):
    kind, pat = check
    if kind == "msg":
        return bool(re.search(pat, item["commit"]["message"], re.I))
    login = (item.get("author") or {}).get("login", "")
    return bool(re.search(pat, login, re.I))


GROUPS = {
    "A_claude": {"n": 35, "want": 500, "cands": [
        ('"Co-Authored-By: Claude"', ("msg", r"co-authored-by:\s*claude"))]},
    "B_lovable": {"n": 16, "want": 150, "cands": [
        ("author:lovable-dev[bot]", ("login", r"^lovable"))]},
    "C_cursor": {"n": 12, "want": 100, "cands": [
        ('"Co-authored-by: Cursor"', ("msg", r"co-authored-by:\s*cursor")),
        ("author:cursoragent", ("login", r"^cursoragent$"))]},
    "C_v0": {"n": 14, "want": 100, "cands": [
        ("author-name:v0", ("login", r"^v0")),
        ('"Co-authored-by: v0"', ("msg", r"co-authored-by:\s*v0"))]},
    "C_replit": {"n": 14, "want": 100, "cands": [
        ('"Replit-Commit-Author: Agent"', ("msg", r"replit-commit-author:\s*agent")),
        ("author:replit-agent", ("login", r"^replit"))]},
}


def stage_search():
    state = load("search.json", {})
    for g, cfg in GROUPS.items():
        st = state.setdefault(g, {"windows": {}, "probe": []})
        if "query" not in st:
            for q, check in cfg["cands"]:
                r = search("search/commits", [("q", f"{q} committer-date:{PERIOD}"),
                                              ("per_page", "50")])
                items = r.get("items", [])
                ok = sum(matches(i, check) for i in items)
                info = {"q": q, "total": r.get("total_count"), "checked": len(items),
                        "match": ok, "error": r.get("error")}
                st["probe"].append(info)
                log(g, info)
                t = r.get("total_count") or 0
                if 500 <= t < 50_000_000 and items and ok / len(items) >= 0.8:
                    st["query"], st["check"], st["total"] = q, check, t
                    break
            else:
                st["query"] = None
            save("search.json", state)
        if not st["query"]:
            continue
        rng = random.Random(f"{SEED}-{g}")
        if g == "A_claude":
            length = lambda r: r.randint(30, 60)
        else:
            base = int(min(6 * 3600, max(60, 150 / (st["total"] / SPAN))))
            length = lambda r, base=base: base
        if st["total"] <= 1500:
            # low volume: page through the whole period instead of sampling windows
            jobs = [(f"page{i}", PERIOD, str(i))
                    for i in range(1, min(10, st["total"] // 100 + 1) + 1)]
        else:
            jobs = [(w, w, "1") for w in windows(rng, cfg["n"], length)]
        for w, when, page in jobs:
            if w in st["windows"]:
                continue
            r = search("search/commits", [
                ("q", f"{st['query']} committer-date:{when}"), ("per_page", "100"),
                ("sort", "committer-date"), ("order", "asc"), ("page", page)])
            if "error" in r:
                log(g, w, "error", r["error"])
                continue
            items = r["items"]
            st["windows"][w] = {
                "total": r["total_count"], "n": len(items),
                "match": sum(matches(i, st["check"]) for i in items),
                "repos": [[i["repository"]["full_name"], i["repository"]["fork"]]
                          for i in items]}
            save("search.json", state)
            log(g, len(st["windows"]), "/", cfg["n"], "total", r["total_count"])


def stage_sample():
    if os.path.exists(P("sample.json")):
        return
    state = load("search.json", {})
    sample, taken = {}, set()
    for g, cfg in GROUPS.items():
        repos = {}
        for w in state.get(g, {}).get("windows", {}).values():
            for name, fork in w["repos"]:
                repos[name] = fork
        nonfork = sorted(n for n, f in repos.items() if not f)
        random.Random(f"{SEED}-pick-{g}").shuffle(nonfork)
        sample[g] = {"unique": len(repos), "forks": sum(repos.values()),
                     "repos": nonfork[: cfg["want"]]}
        log(g, "unique", len(repos), "forks", sum(repos.values()), "picked",
            len(sample[g]["repos"]))
    save("sample.json", sample)


def stage_meta():
    sample = load("sample.json", {})
    meta = load("meta.json", {})
    todo = sorted({r for g in sample.values() for r in g["repos"]} - set(meta))
    log("meta todo", len(todo))

    def run(batch):
        q = " ".join(f"repo:{r}" for r in batch) + " fork:true"
        r = search("search/repositories", [("q", q), ("per_page", "100")])
        if "error" in r:
            if len(batch) > 1:
                run(batch[: len(batch) // 2])
                run(batch[len(batch) // 2:])
            else:
                meta[batch[0]] = None
            return
        got = {i["full_name"].lower(): i["created_at"] for i in r["items"]}
        for name in batch:
            meta[name] = got.get(name.lower())

    for i in range(0, len(todo), 25):
        run(todo[i: i + 25])
        save("meta.json", meta)
        if i % 100 == 0:
            log("meta", i, "/", len(todo))


SKIP = re.compile(r"(^|/)(node_modules|dist|build|\.next|vendor|\.venv|venv|"
                  r"site-packages|Pods|third_party|__pycache__)/")
AGENT_DIR = re.compile(r"(^|/)\.(claude|agents?|cursor|codex|github|specify|gemini|"
                       r"opencode|windsurf)/")


def rank(path):
    parts = path.split("/")
    depth = len(parts) - 1
    if depth == 0:
        tier = 0
    elif parts[0] in ("apps", "frontend", "client", "web", "backend", "server"):
        tier = 1
    else:
        tier = 2
    if re.search(r"(^|/)(examples?|templates?|skills?|test|tests|fixtures|docs?)/", path):
        tier = 3
    return (tier, depth, path)


def pick(paths, pattern, k):
    rx = re.compile(pattern)
    c = [p for p in paths
         if rx.search(p) and not SKIP.search(p) and not AGENT_DIR.search(p)]
    return sorted(c, key=rank)[:k]


def py_name(s):
    m = re.match(r"\s*['\"]?([A-Za-z0-9][A-Za-z0-9_.\-]*)", s)
    return m.group(1).lower().replace("_", "-") if m else None


def parse_manifest(path, text):
    """Keep dependency names only (no authors, no emails)."""
    base = path.rsplit("/", 1)[-1]
    try:
        if base == "package.json":
            j = json.loads(text.lstrip("\ufeff"))
            deps = set()
            for k in ("dependencies", "devDependencies"):
                deps |= set((j.get(k) or {}).keys())
            return {"deps": sorted(deps), "workspaces": bool(j.get("workspaces"))}
        if base == "manifest.json":
            j = json.loads(text.lstrip("\ufeff"))
            return {"ext": "manifest_version" in j}
        if base == "pubspec.yaml":
            return {"deps": sorted(set(re.findall(r"^\s+([a-z0-9_]+):", text, re.M)))}
        if base == "pyproject.toml":
            import tomllib
            j = tomllib.loads(text)
            pr = j.get("project") or {}
            raw = list(pr.get("dependencies") or [])
            for v in (pr.get("optional-dependencies") or {}).values():
                raw += v
            for v in (j.get("dependency-groups") or {}).values():
                raw += [x for x in v if isinstance(x, str)]
            poetry = ((j.get("tool") or {}).get("poetry") or {})
            raw += list((poetry.get("dependencies") or {}).keys())
            return {"deps": sorted({py_name(x) for x in raw} - {None})}
        if base == "Pipfile":
            return {"deps": sorted({x.lower() for x in re.findall(
                r"^\s*\"?([A-Za-z0-9_.\-]+)\"?\s*=", text, re.M)})}
        lines = [x for x in text.replace("\x00", "").splitlines()
                 if x.strip() and not x.strip().startswith(("#", "-"))]
        return {"deps": sorted({py_name(x) for x in lines} - {None})}
    except Exception as e:
        return {"parse_error": type(e).__name__}


EXT_HINT = re.compile(r"(^|/)(background|content|content[-_]script|popup|sidepanel|"
                      r"service[-_]worker)\.(js|ts|html|tsx)$", re.I)


def fetch_repo(name):
    status, body = core(f"repos/{name}/git/trees/HEAD?recursive=1")
    if status == -1:
        return None
    if status != 200:
        return {"repo": name, "error": status}
    j = json.loads(body)
    blobs = {t["path"]: t["sha"] for t in j["tree"] if t["type"] == "blob"}
    paths = [p for p in blobs if not re.search(r"(^|/)node_modules/", p)]
    rec = {"repo": name, "truncated": j.get("truncated", False),
           "n_files": len(blobs), "paths": paths[:30000], "manifests": {}}
    want = pick(paths, r"(^|/)package\.json$", 4)
    want += pick(paths, r"(^|/)(requirements[^/]*\.txt|pyproject\.toml|Pipfile)$", 2)
    want += pick(paths, r"(^|/)pubspec\.yaml$", 1)
    if any(EXT_HINT.search(p) for p in paths if not SKIP.search(p)):
        want += pick(paths, r"^([^/]+/){0,2}manifest\.json$", 1)
    for p in want:
        status, text = core(f"repos/{name}/git/blobs/{blobs[p]}", raw=True)
        if status == -1:
            return None
        rec["manifests"][p] = (parse_manifest(p, text) if status == 200
                               else {"http_error": status})
    return rec


def stage_fetch():
    sample = load("sample.json", {})
    done = set()
    if os.path.exists(P("repos.jsonl")):
        with open(P("repos.jsonl")) as f:
            done = {json.loads(line)["repo"] for line in f}
    for g, info in sample.items():
        todo = [r for r in info["repos"] if r not in done]
        log("fetch", g, len(todo), "core used", usage["core"])
        with ThreadPoolExecutor(3) as ex, open(P("repos.jsonl"), "a") as out:
            for i, rec in enumerate(ex.map(fetch_repo, todo)):
                if rec:
                    out.write(json.dumps(rec) + "\n")
                    out.flush()
                    done.add(rec["repo"])
                if i % 50 == 0:
                    save("usage.json", usage)
                    log("fetch", g, i, "core used", usage["core"])
        save("usage.json", usage)
    log("done", usage)


if __name__ == "__main__":
    for s in sys.argv[1:] or ["search", "sample", "meta", "fetch"]:
        globals()["stage_" + s]()
    save("usage.json", usage)
    log("ALL DONE", usage)
