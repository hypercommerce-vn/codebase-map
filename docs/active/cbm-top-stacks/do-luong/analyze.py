# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Classify fetched repos, print tables, write summary.json. --check SEED N for audit."""
import collections, json, math, os, random, re, sys

D = os.path.dirname(os.path.abspath(__file__))
P = lambda n: os.path.join(D, n)

SKIP = re.compile(r"(^|/)(node_modules|dist|build|\.next|vendor|\.venv|venv|"
                  r"site-packages|Pods|third_party|3rdparty|__pycache__)/")
AGENT_DIR = re.compile(r"(^|/)\.(claude|agents?|cursor|codex|github|specify|gemini|"
                       r"opencode|windsurf|husky|vscode)/")
SCAFFOLD = re.compile(r"(^|/)mockup-sandbox/")
SIDE = re.compile(r"(^|/)(mockup-sandbox|examples?|templates?|skills?|tests?|fixtures|docs?|website|"
                  r"references?)/")

LANG = {"ts": "TS", "tsx": "TS", "mts": "TS", "cts": "TS", "js": "JS", "jsx": "JS",
        "mjs": "JS", "cjs": "JS", "py": "Python", "ipynb": "Python", "swift": "Swift",
        "kt": "Kotlin", "java": "Java", "dart": "Dart", "go": "Go", "rs": "Rust",
        "cs": "C#", "php": "PHP", "rb": "Ruby", "c": "C/C++", "h": "C/C++",
        "cpp": "C/C++", "cc": "C/C++", "hpp": "C/C++", "ino": "C/C++",
        "html": "HTML", "htm": "HTML", "vue": "Vue", "svelte": "Svelte",
        "astro": "Astro", "sh": "Shell", "bash": "Shell", "ps1": "Shell",
        "bat": "Shell", "lua": "Lua", "luau": "Lua", "gd": "GDScript", "sol": "Solidity",
        "r": "R", "scala": "Scala", "ex": "Elixir", "exs": "Elixir", "zig": "Zig",
        "m": "ObjC/Matlab", "mm": "ObjC/Matlab", "nix": "Nix", "tf": "Terraform",
        "jl": "Julia", "clj": "Clojure", "hs": "Haskell", "ml": "OCaml", "pl": "Perl",
        "liquid": "Liquid", "gs": "JS", "lean": "Lean", "asm": "ASM"}


def lang_count(paths):
    c = collections.Counter()
    for p in paths:
        if SKIP.search(p) or AGENT_DIR.search(p) or SCAFFOLD.search(p) or p.endswith((".min.js", ".d.ts")):
            continue
        ext = p.rsplit(".", 1)[-1].lower() if "." in p.rsplit("/", 1)[-1] else ""
        if ext in LANG:
            c[LANG[ext]] += 1
    return c


def classify(rec):
    paths = [p for p in rec["paths"] if not SKIP.search(p) and not SCAFFOLD.search(p)]
    live = [p for p in paths if not AGENT_DIR.search(p)]
    lc = lang_count(rec["paths"])
    total = sum(lc.values())
    share = lambda *k: sum(lc[x] for x in k) / total if total else 0
    jsish = share("TS", "JS", "HTML", "Vue", "Svelte", "Astro")

    def has(rx):
        return any(re.search(rx, p) for p in live)

    mans = rec["manifests"]
    main = {p: m for p, m in mans.items() if not SIDE.search(p)} or mans
    if jsish < 0.3:
        main = {p: m for p, m in main.items()
                if not re.match(r"(docs?|website|site|landing)/", p)}
    pj = [set(m.get("deps", [])) for p, m in main.items() if p.endswith("package.json")]
    node = set().union(*pj) if pj else set()
    py, pub = set(), set()
    for p, m in main.items():
        base = p.rsplit("/", 1)[-1]
        if base == "pubspec.yaml":
            pub |= set(m.get("deps", []))
        elif base not in ("package.json", "manifest.json"):
            py |= set(m.get("deps", []))
    nhas = lambda *k: any(x in node for x in k)
    pref = lambda s: any(x.startswith(s) for x in node)

    f = set()
    def add(name, cond):
        if cond:
            f.add(name)

    add("next", nhas("next") or not pj and has(r"(^|/)next\.config\.(js|mjs|ts)$"))
    add("tanstack-start", nhas("@tanstack/react-start", "@tanstack/start"))
    add("expo-rn", nhas("expo", "react-native"))
    add("react-router", nhas("react-router", "react-router-dom") or pref("@react-router/"))
    add("react", nhas("react"))
    for d in pj:
        if ("react" in d and ({"vite", "@vitejs/plugin-react",
                               "@vitejs/plugin-react-swc"} & d)
                and not {"next", "expo", "@tanstack/react-start", "react-native",
                         "@react-router/dev", "@remix-run/react"} & d):
            f.add("vite-react")
    # workspace: vite in one manifest, react in another
    if ("react" in node and "vite" in node
            and not f & {"next", "expo-rn", "tanstack-start", "vite-react"}
            and not nhas("@react-router/dev", "@remix-run/react")):
        f.add("vite-react")
    add("vue-nuxt", nhas("vue", "nuxt") or "Vue" in lc and share("Vue") > 0.1)
    add("svelte-sveltekit", nhas("svelte", "@sveltejs/kit"))
    add("astro", nhas("astro"))
    add("angular", nhas("@angular/core"))
    add("capacitor", nhas("@capacitor/core"))
    add("express", nhas("express"))
    add("hono", nhas("hono"))
    add("fastify", nhas("fastify"))
    add("nestjs", nhas("@nestjs/core"))
    add("fastapi", "fastapi" in py)
    add("flask", "flask" in py)
    add("django", "django" in py or (has(r"(^|/)manage\.py$") and has(r"(^|/)settings(\.py|/)")))
    add("streamlit-gradio", bool(py & {"streamlit", "gradio"}) or has(r"(^|/)streamlit_app\.py$"))
    add("supabase", pref("@supabase/") or "supabase" in node | py
        or "supabase_flutter" in pub
        or has(r"(^|/)supabase/(config\.toml$|migrations/|functions/)"))
    add("firebase", nhas("firebase", "firebase-admin", "firebase-functions")
        or pref("@react-native-firebase/") or bool(py & {"firebase-admin"})
        or bool(pub & {"firebase_core", "cloud_firestore"})
        or has(r"(^|/)(firebase\.json|google-services\.json|GoogleService-Info\.plist|firestore\.rules)$"))
    add("convex", nhas("convex") or has(r"(^|/)convex/schema\.ts$"))
    add("prisma", nhas("prisma", "@prisma/client") or has(r"(^|/)schema\.prisma$"))
    add("drizzle", nhas("drizzle-orm"))
    add("mongodb", nhas("mongodb", "mongoose") or bool(py & {"pymongo", "motor"}))
    add("electron", nhas("electron"))
    add("tauri", pref("@tauri-apps/") or has(r"(^|/)tauri\.conf\.json5?$"))
    add("chrome-extension", any(m.get("ext") for m in mans.values())
        or nhas("wxt", "plasmo", "@crxjs/vite-plugin"))
    add("flutter", has(r"(^|/)pubspec\.yaml$") and lc["Dart"] > 0)
    add("swift", lc["Swift"] > 0 or has(r"\.xcodeproj/|(^|/)Package\.swift$"))
    android = has(r"(^|/)AndroidManifest\.xml$")
    add("kotlin-android", android and lc["Kotlin"] > 0
        and not f & {"expo-rn", "flutter"})
    add("laravel-php", has(r"(^|/)artisan$") and lc["PHP"] > 0)
    add("rails", has(r"(^|/)config/routes\.rb$") and has(r"(^|/)Gemfile$"))
    add("go", has(r"(^|/)go\.mod$") and lc["Go"] > 0)
    add("rust", has(r"(^|/)Cargo\.toml$") and lc["Rust"] > 0)
    add("dotnet", has(r"\.(csproj|sln|slnx|fsproj)$") and not has(r"(^|/)ProjectSettings/"))
    add("java-spring", has(r"(^|/)(pom\.xml|build\.gradle(\.kts)?)$")
        and has(r"src/main/resources/application[^/]*\.(properties|ya?ml)$") and not android)
    add("game-phaser-three", nhas("phaser", "three", "@react-three/fiber"))
    add("unity-godot", has(r"(^|/)ProjectSettings/ProjectVersion\.txt$")
        or has(r"(^|/)project\.godot$"))
    manifest_any = has(r"(^|/)(package\.json|requirements[^/]*\.txt|pyproject\.toml|"
                       r"Pipfile|setup\.py|go\.mod|Cargo\.toml|pubspec\.yaml|Gemfile|"
                       r"composer\.json|pom\.xml|build\.gradle(\.kts)?|Package\.swift)$|"
                       r"\.(csproj|sln|xcodeproj)(/|$)")
    pyweb = f & {"fastapi", "flask", "django"}
    entry = has(r"^([^/]+/)?index\.html$") or share("HTML") >= 0.3
    add("static-html", lc["HTML"] > 0 and entry and not manifest_any
        and share("HTML", "JS") >= 0.6)
    add("python-nonweb", share("Python") >= 0.4 and not pyweb
        and "streamlit-gradio" not in f)
    add("docs-config-only", total == 0)
    return primary(f, lc, share, node, android, entry), f, total, lc


def baas(f):
    for k, n in (("supabase", "Supabase"), ("firebase", "Firebase"), ("convex", "Convex")):
        if k in f:
            return n
    return None


PLAIN_WEB = "Web HTML/JS thuần (không framework)"


def primary(f, lc, share, node, android, entry):
    """First matching rule wins: this order is the published priority."""
    if "docs-config-only" in f:
        return "Chỉ tài liệu/cấu hình"
    if "tauri" in f:
        return "Desktop: Tauri"
    if "electron" in f:
        return "Desktop: Electron"
    if "chrome-extension" in f:
        return "Tiện ích trình duyệt"
    for flag, label in (("flutter", "Flutter"), ("expo-rn", "Expo/React Native")):
        if flag in f:
            if f & {"fastapi", "flask", "django"} and share("Python") >= 0.05:
                return f"{label} + Python API"
            if baas(f):
                return f"{label} + {baas(f)}"
            if "next" in f:
                return f"{label} + web Next.js"
            if f & {"express", "hono", "fastify", "nestjs"}:
                return f"{label} + Node API"
            return label
    if "swift" in f and share("Swift") >= 0.3:
        return "Swift/SwiftUI (native)"
    if android and share("Kotlin", "Java") >= 0.3:
        return "Android (Kotlin/Java)"
    if "unity-godot" in f:
        return "Game Unity/Godot"
    if "laravel-php" in f:
        return "Laravel (PHP)"
    if "rails" in f:
        return "Rails"

    if share("PHP") >= 0.4:
        return "PHP (không Laravel)"
    pyweb = f & {"fastapi", "flask", "django"} if share("Python") >= 0.05 else set()
    jsish = share("TS", "JS", "HTML", "Vue", "Svelte", "Astro")
    fe = None
    if jsish < 0.05:
        pass
    elif "next" in f:
        fe = "next"
    elif "tanstack-start" in f:
        fe = "tanstack"
    elif node & {"@react-router/dev", "@remix-run/react"}:
        fe = "reactother"
    elif "vite-react" in f:
        fe = "vite"
    elif "astro" in f:
        fe = "Astro"
    elif "react" in f:
        fe = "reactother"
    else:
        for k, n in (("vue-nuxt", "Vue/Nuxt"), ("svelte-sveltekit", "Svelte/SvelteKit"),
                     ("astro", "Astro"), ("angular", "Angular")):
            if k in f:
                fe = n
                break
    if fe:
        reactish = fe in ("next", "tanstack", "vite", "reactother")
        for k, lang, n in (("go", ("Go",), "Go"), ("rust", ("Rust",), "Rust"),
                           ("java-spring", ("Java", "Kotlin"), "Java"),
                           ("dotnet", ("C#",), ".NET")):
            if k in f and share(*lang) >= 0.15 and share(*lang) > share("Python"):
                return f"Web FE + {n}"
        if pyweb:
            if not reactish:
                return "FE khác + Python API"
            return "React/Next + " + ("FastAPI" if "fastapi" in pyweb else "Django/Flask")
        b = baas(f)
        if fe == "reactother" and share("Python") >= 0.5:
            return "Web FE + Python (không framework web)"
        if fe == "next":
            if b:
                return f"Next.js + {b}"
            if f & {"prisma", "drizzle", "mongodb"}:
                return "Next.js + DB riêng (Prisma/Drizzle/Mongo)"
            return "Next.js (không BaaS/ORM)"
        if fe == "tanstack":
            return "TanStack Start" + (f" + {b}" if b else "")
        if fe == "vite":
            if b:
                return f"Vite React + {b}"
            if f & {"express", "hono", "fastify", "nestjs"}:
                return "Vite React + Node API"
            return "Vite React (không BaaS/API riêng)"
        if fe == "reactother":
            return "React khác (Remix, CRA, thư viện React)"
        return f"{fe} + {b}" if b else fe
    if "fastapi" in pyweb:
        return "Python web: FastAPI"
    if pyweb:
        return "Python web: Flask/Django"
    if "streamlit-gradio" in f:
        return "Python: Streamlit/Gradio"
    if f & {"express", "hono", "fastify", "nestjs"}:
        return "Node API (Express/Hono/Fastify/Nest)"
    if "game-phaser-three" in f:
        return "Game web (Phaser/Three.js)"
    if "static-html" in f:
        return PLAIN_WEB
    total = sum(lc.values())
    code_first = any(share(k) >= 0.2 for k in lc if k not in ("HTML", "Shell"))
    top = max(lc, key=lambda k: (k != "Shell" and not (k == "HTML" and code_first),
                                 lc[k], k))
    if "swift" in f and top == "Swift":
        return "Swift/SwiftUI (native)"
    if top == "Python" or share("Python") >= 0.4:
        return "Python không web (script/CLI/ML)"
    if top == "Go":
        return "Go"
    if top == "Rust":
        return "Rust"
    if top == "C#":
        return ".NET (C#)"
    if top in ("Java", "Kotlin"):
        return "Java/Spring" if "java-spring" in f else "Java/Kotlin khác"
    if share("TS", "JS", "HTML") >= 0.5 and top in ("TS", "JS", "HTML"):
        if "vite" in node:
            return "Vanilla JS/TS + Vite"
        if entry:
            return PLAIN_WEB
        return "Node/TS không framework (CLI, thư viện, script)"
    return "Ngôn ngữ khác (C/C++, Shell, Lua...)"


def wilson(k, n, z=1.96):
    if not n:
        return (0, 0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(100 * (c - h), 1), round(100 * (c + h), 1))


def cell(k, n):
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "pct": round(100 * k / n, 1) if n else None,
            "ci95": [lo, hi]}


def load_all():
    sample = json.load(open(P("sample.json")))
    meta = json.load(open(P("meta.json")))
    recs = {}
    for line in open(P("repos.jsonl")):
        r = json.loads(line)
        recs[r["repo"]] = r
    return sample, meta, recs


def table(rows):
    n = len(rows)
    c = collections.Counter(r["primary"] for r in rows)
    fl = collections.Counter(x for r in rows for x in r["flags"])
    sb = {}
    for k in ("next", "vite-react", "expo-rn"):
        sub = [r for r in rows if k in r["flags"]]
        sb[k] = cell(sum("supabase" in r["flags"] for r in sub), len(sub))
    langs = collections.Counter(r["toplang"] for r in rows)
    return {"n": n,
            "primary": {k: cell(v, n) for k, v in c.most_common()},
            "flags": {k: cell(v, n) for k, v in fl.most_common()},
            "supabase_within": sb,
            "top_language": {k: cell(v, n) for k, v in langs.most_common()}}


def main():
    sample, meta, recs = load_all()
    search = json.load(open(P("search.json")))
    try:
        verify = json.load(open(P("verify.json")))
    except FileNotFoundError:
        verify = {}
    out = {"usage": json.load(open(P("usage.json"))), "groups": {}}
    for g, info in sample.items():
        rows, errors, trunc, missing = [], collections.Counter(), 0, 0
        ver = verify.get(g, {})
        seen, good = set(), set()
        for w in ver.values():
            for name, ok in w["repos"]:
                seen.add(name)
                if ok:
                    good.add(name)
        # A is only spot-checked (10 of 35 windows); B, Cursor, Replit are checked in full
        full = g in ("B_lovable", "C_cursor", "C_replit")
        kept = [n for n in info["repos"] if not full or n in good]
        dropped = len(info["repos"]) - len(kept)
        for name in kept:
            r = recs.get(name)
            if r is None:
                missing += 1
                continue
            if "error" in r:
                errors[str(r["error"])] += 1
                continue
            trunc += bool(r["truncated"])
            prim, flags, total, lc = classify(r)
            rows.append({"primary": prim, "flags": flags, "created": meta.get(name),
                         "toplang": max(lc, key=lambda k: (lc[k], k)) if lc else "(không mã)"})
        owners = collections.Counter(n.split("/")[0] for n in info["repos"])
        st = search.get(g, {})
        out["groups"][g] = {
            "query": st.get("query"), "period_total_commits": st.get("total"),
            "probe": st.get("probe"), "windows": len(st.get("windows", {})),
            "window_items": sum(w["n"] for w in st.get("windows", {}).values()),
            "window_items_matching": sum(w["match"] for w in st.get("windows", {}).values()),
            "unique_repos": info["unique"], "forks_removed": info["forks"],
            "picked": len(info["repos"]), "dropped_unverified": dropped,
            "verify_items": sum(w["items"] for w in ver.values()),
            "verify_strict": sum(w["strict"] for w in ver.values()),
            "verify_windows": len(ver),
            "errors": dict(errors), "truncated": trunc,
            "not_fetched": missing, "owners": len(owners),
            "max_repos_one_owner": max(owners.values(), default=0),
            "created_unknown": sum(r["created"] is None for r in rows),
            "all": table(rows),
            "created_2026_12": table([r for r in rows
                                      if (r["created"] or "") >= "2026-12-01"]),
            "apps": table([r for r in rows if r["primary"] != "Chỉ tài liệu/cấu hình"]),
        }
    json.dump(out, open(P("summary.json"), "w"), ensure_ascii=False, indent=1)
    for g, v in out["groups"].items():
        print("=" * 20, g, {k: v[k] for k in v if k not in
                            ("all", "created_2026_12", "apps", "probe")})
        for sub in ("all", "created_2026_12", "apps"):
            t = v[sub]
            print("--", sub, "n=", t["n"])
            print("  P:", "; ".join(f"{k}={c['k']},{c['pct']}%[{c['ci95'][0]}-{c['ci95'][1]}]"
                                   for k, c in t["primary"].items()))
            print("  F:", "; ".join(f"{k}={c['k']},{c['pct']}" for k, c in t["flags"].items()))
            print("  SB:", {k: (c["k"], c["n"], c["pct"], c["ci95"])
                            for k, c in t["supabase_within"].items()})
    print(out["usage"])


def check(seed, n, exclude_seeds=()):
    sample, meta, recs = load_all()
    pool = sorted(r for g in sample.values() for r in g["repos"]
                  if r in recs and "error" not in recs[r])
    used = set()
    for s in exclude_seeds:
        used |= set(random.Random(s).sample([p for p in pool if p not in used], 25))
    pool = [p for p in pool if p not in used]
    for i, name in enumerate(random.Random(seed).sample(pool, n), 1):
        r = recs[name]
        prim, flags, total, lc = classify(r)
        live = [p for p in r["paths"] if not SKIP.search(p)]
        top = collections.Counter(p.split("/")[0] + ("/" if "/" in p else "") for p in live)
        print(f"#{i} => {prim} | flags={sorted(flags)} | files={r['n_files']} "
              f"lang={dict(lc.most_common(5))}")
        print("   top:", " ".join(f"{k}{'(%d)' % v if k.endswith('/') else ''}"
                                  for k, v in top.most_common(18)))
        for p, m in r["manifests"].items():
            deps = m.get("deps")
            print("   ", p, ",".join(deps[:28]) + (f" +{len(deps)-28}" if len(deps) > 28
                                                  else "") if deps is not None else m)
        code = [p for p in live if p.rsplit(".", 1)[-1] in LANG and not AGENT_DIR.search(p)]
        print("    code:", " ".join(random.Random(i).sample(code, min(10, len(code)))))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--check"]:
        check(int(sys.argv[2]), int(sys.argv[3]), [int(x) for x in sys.argv[4:]])
    else:
        main()
