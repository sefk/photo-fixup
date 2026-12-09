import json, math, collections
from datetime import datetime
T = ["claude", "qwen4", "flash"]
F = {t: {(f["asset_id"].upper(), f["category"]): f for f in map(json.loads, open(f"{t}/out/library/findings.jsonl"))} for t in T}
def km(a, b):
    p = math.pi/180; h = math.sin((b[0]-a[0])*p/2)**2 + math.cos(a[0]*p)*math.cos(b[0]*p)*math.sin((b[1]-a[1])*p/2)**2
    return 12742*math.asin(math.sqrt(h))
common = [k for k in F["claude"] if k[1]=="location" and k in F["qwen4"] and k in F["flash"]]
for a, b in (("claude","qwen4"),("claude","flash"),("qwen4","flash")):
    d = []
    for k in common:
        pa, pb = F[a][k].get("proposed"), F[b][k].get("proposed")
        if pa and pb and pa.get("lat") is not None and pb.get("lat") is not None: d.append(km((pa["lat"],pa["lon"]),(pb["lat"],pb["lon"])))
    d.sort(); n=len(d)
    print(f"loc proposals {a} vs {b}: n={n} median {d[n//2]:.2f} km, <1km {sum(x<1 for x in d)/n:.0%}, <25km {sum(x<25 for x in d)/n:.0%}, >100km {sum(x>100 for x in d)}")
# qwen4/flash location findings claude lacks: confidence distribution
for t in ("qwen4","flash"):
    extra=[f for k,f in F[t].items() if k[1]=="location" and k not in F["claude"]]
    c=collections.Counter(round(f["confidence"],1) for f in extra); print(t,"location not in claude:",len(extra),sorted(c.items()))
def nd(s):
    try: return datetime.fromisoformat(s.replace("Z","+00:00")).replace(tzinfo=None)
    except Exception: return None
dk=[k for k in set(F["claude"])|set(F["qwen4"])|set(F["flash"]) if k[1]=="date"]
agree=dis=0; ex=[]
for k in dk:
    ps={t:nd(F[t][k]["proposed"]["date"]) for t in T if k in F[t] and F[t][k].get("proposed") and F[t][k]["proposed"].get("date")}
    if len(ps)>=2:
        v=list(ps.values()); spread=max(v)-min(v)
        if spread.total_seconds()<=3600: agree+=1
        else:
            dis+=1
            if len(ex)<8: ex.append((k[0][:8],{t:(F[t][k]["issue"],str(p)) for t,p in ps.items()}))
print("date fixes proposed by >=2 teams: agree within 1h", agree, "disagree", dis)
for e in ex: print("  ",e)
only=[f for k,f in F["claude"].items() if k[1]=="date" and k not in F["qwen4"] and k not in F["flash"]]
print("only-claude date:", collections.Counter((f["issue"],f["confidence"]) for f in only).most_common(5))
only=[f for k,f in F["qwen4"].items() if k[1]=="date" and k not in F["claude"] and k not in F["flash"]]
print("only-qwen4 date:", collections.Counter((f["issue"],f["confidence"]) for f in only).most_common(6))
for f in only[:4]: print("   ", f["issue"], f["evidence"][:230])
for t in T:
    g=collections.Counter(f.get("group") for f in F[t].values() if f["issue"]=="date_shifted")
    print(t,"shifted groups:",g.most_common(6))
    seen=set()
    for f in F[t].values():
        if f["issue"]=="date_shifted" and f.get("group") not in seen and len(seen)<4: seen.add(f.get("group")); print("    ",f["confidence"],f["evidence"][:240])
