# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Rank combos from summary.json; two segments, sensitivity over weights."""
import json,sys
S=json.load(open(sys.argv[1]))["groups"]
FAM=[("Next.js",("Next.js",)),("TanStack Start",("TanStack Start",)),("Vite React",("Vite React",)),
("HTML/JS thuan",("Web HTML/JS","HTML/JS","Vanilla JS")),("Python script/CLI/ML",("Python không web",)),
("Python web",("Python web","Python: Streamlit")),("React/Next + Python API",("React/Next +","FE khác + Python")),
("Node/TS (API, CLI)",("Node/TS","Node API")),("Desktop Electron/Tauri",("Desktop",)),("Expo/React Native",("Expo",)),
("Flutter",("Flutter",)),("Swift native",("Swift",)),("Android native",("Android",)),("Laravel",("Laravel",)),
("Astro",("Astro",)),("Vue/Nuxt",("Vue",)),("Svelte",("Svelte",)),(".NET",(".NET","Web FE + .NET")),("Rust",("Rust","Web FE + Rust")),
("Go",("Go","Web FE + Go")),("Java",("Java","Web FE + Java")),("Browser extension",("Tiện ích",)),("Game",("Game",)),("React khac",("React khác",))]
def fam(l):
    for n,ps in FAM:
        if any(l.startswith(p) for p in ps): return n
    return "Khac: "+l
def prim(g,view):
    v=S[g][view]; p=v.get("primary") or v.get("P")
    n=v["n"]; out={}
    it=p.items() if isinstance(p,dict) else [(r[0],r[1]) for r in p]
    for l,c in it:
        c=c if isinstance(c,(int,float)) else (c.get("count") or c.get("k") or c.get("n") if isinstance(c,dict) else c[0]); out[fam(l)]=out.get(fam(l),0)+c
    return n,out
if __name__=="__main__":
    view=sys.argv[2] if len(sys.argv)>2 else "apps"
    D={g:prim(g,view) for g in S if S[g]}
    D={g:x for g,x in D.items() if x[0]}
    keys=sorted({k for _,o in D.values() for k in o})
    asst=[g for g in D if "claude" in g or "cursor" in g]; bld=[g for g in D if g not in asst]
    sh=lambda g,k:100*D[g][1].get(k,0)/D[g][0]
    print({g:D[g][0] for g in D})
    rows=[(k,*[sh(g,k) for g in D],sum(sh(g,k) for g in asst)/len(asst),sum(sh(g,k) for g in bld)/max(1,len(bld))) for k in keys]
    ranks={}
    for w in (.3,.5,.7):
        o=sorted(rows,key=lambda r:-(w*r[-2]+(1-w)*r[-1]))
        for i,r in enumerate(o,1): ranks.setdefault(r[0],{})[w]=i
    print("combo |"," | ".join(D),"| asst | build | r30 r50 r70")
    for r in sorted(rows,key=lambda r:ranks[r[0]][.5]): print(r[0],"|"," | ".join(f"{x:.1f}" for x in r[1:]),"|",*ranks[r[0]].values())
