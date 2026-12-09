import json, collections, itertools
T = ["claude", "qwen4", "flash"]
F = {t: [json.loads(l) for l in open(f"{t}/out/library/findings.jsonl")] for t in T}
for t in T:
    c = collections.Counter(f["issue"] for f in F[t]); p = collections.Counter(f["issue"] for f in F[t] if f.get("proposed"))
    print(t, len(F[t]), {k: f"{v} ({p[k]} w/ fix)" for k, v in sorted(c.items())})
for cat in ("date", "location"):
    S = {t: {f["asset_id"].upper() for f in F[t] if f["category"] == cat} for t in T}
    allk = set().union(*S.values())
    print(f"\n{cat}: union {len(allk)}  all3 {len(S['claude']&S['qwen4']&S['flash'])}")
    for a, b in itertools.combinations(T, 2): print(f"  {a}&{b}: {len(S[a]&S[b])}")
    for t in T:
        others = set().union(*(S[o] for o in T if o != t)); print(f"  only {t}: {len(S[t]-others)}")
