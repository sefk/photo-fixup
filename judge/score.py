"""score.py truth.json findings.jsonl -> precision/recall/fix accuracy."""
import json, math, sys
from datetime import datetime
truth = json.load(open(sys.argv[1]))
finds = [json.loads(l) for l in open(sys.argv[2]) if l.strip()]
tkey = {(t["asset_id"], t["category"]): t for t in truth}
def km(a, b, c, d):
    p = math.pi / 180
    h = math.sin((c - a) * p / 2) ** 2 + math.cos(a * p) * math.cos(c * p) * math.sin((d - b) * p / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))
def naive(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=None) if s else None
def fix_ok(t, f):
    want, got = t["proposed"], f.get("proposed")
    if want is None: return None            # flag-only: no fix expected
    if not got: return False
    if "date" in want:
        try: return abs((naive(got.get("date")) - naive(want["date"])).total_seconds()) <= 120
        except Exception: return False
    try: return km(want["lat"], want["lon"], float(got["lat"]), float(got["lon"])) <= 5
    except Exception: return False
byk = {}
for f in finds: byk.setdefault((f.get("asset_id"), f.get("category")), []).append(f)
tp = fp = fn = opt = code_ok = fix_n = fix_good = bogus_fix = 0
fps, fns, by_issue = [], [], {}
for k, fs in byk.items():
    t = tkey.get(k)
    if t is None: fp += 1; fps.append((k, [f.get("issue") for f in fs])); continue
    if t["optional"]: opt += 1; continue
    tp += 1
    if any(f.get("issue") in t["issues"] for f in fs): code_ok += 1
    r = [fix_ok(t, f) for f in fs]
    if t["proposed"] is not None:
        fix_n += 1; fix_good += any(x is True for x in r)
    elif any(f.get("proposed") for f in fs): bogus_fix += 1
for k, t in tkey.items():
    if t["optional"]: continue
    hit = k in byk; d = by_issue.setdefault(t["issues"][0], [0, 0]); d[1] += 1; d[0] += hit
    if not hit: fn += 1; fns.append(k)
P = tp / (tp + fp) if tp + fp else 0; R = tp / (tp + fn) if tp + fn else 0
print(json.dumps(dict(findings=len(finds), tp=tp, fp=fp, fn=fn, optional_hits=opt, precision=round(P, 3), recall=round(R, 3),
    f1=round(2 * P * R / (P + R), 3) if P + R else 0, issue_code_right=f"{code_ok}/{tp}", fix_right=f"{fix_good}/{fix_n}",
    proposed_on_flag_only=bogus_fix, recall_by_issue={k: f"{a}/{b}" for k, (a, b) in by_issue.items()}), indent=1))
print("FALSE POSITIVES:", *fps[:40], sep="\n  ")
print("MISSED:", *fns[:40], sep="\n  ")
