# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Read real package.json files that the Replit scaffold had crowded out."""
import json, os, re, sys
from concurrent.futures import ThreadPoolExecutor

D = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, D)
import collect as C  # noqa: E402

SCAF = re.compile(r"(^|/)mockup-sandbox/")
sample = C.load("sample.json", {})
wanted_repos = {r for g in sample.values() for r in g["repos"]}
recs = [json.loads(line) for line in open(C.P("repos.jsonl"))]
jobs = []
for r in recs:
    if r["repo"] not in wanted_repos or "error" in r:
        continue
    if not any(SCAF.search(p) for p in r["paths"]):
        continue
    real = [p for p in r["paths"] if not SCAF.search(p)]
    for p in C.pick(real, r"(^|/)package\.json$", 4):
        if p not in r["manifests"]:
            jobs.append((r, p))
print("repos", len({j[0]["repo"] for j in jobs}), "calls needed", len(jobs))
if sys.argv[1:] != ["run"]:
    raise SystemExit
C.CORE_CAP = C.usage["core"] + min(len(jobs), 150)


def one(job):
    r, p = job
    status, text = C.core(f"repos/{r['repo']}/contents/{p.replace(' ', '%20')}", raw=True)
    if status == 200:
        r["manifests"][p] = C.parse_manifest(p, text)
    return status


with ThreadPoolExecutor(3) as ex:
    st = list(ex.map(one, jobs))
print("ok", st.count(200), "of", len(st), "skipped by cap", st.count(-1))
with open(C.P("repos.jsonl.tmp"), "w") as f:
    for r in recs:
        f.write(json.dumps(r) + "\n")
os.replace(C.P("repos.jsonl.tmp"), C.P("repos.jsonl"))
C.save("usage.json", C.usage)
