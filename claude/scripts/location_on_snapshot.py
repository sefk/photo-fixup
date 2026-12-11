"""Run the location detectors on the real-library snapshot and summarise.

The library path is only used to build path strings; it is never accessed.
Usage: uv run python scripts/location_on_snapshot.py [--examples N] [--cache]
"""
from __future__ import annotations

import argparse
import pickle
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from photofix.detect import location  # noqa: E402
from photofix.scan_library import scan_library  # noqa: E402

LIBRARY = "/Volumes/ext1/Photos Library.photoslibrary"   # path strings only
DB = "/Users/sefk/src/photo-fixup/data/snapshot/Photos.sqlite"
OUT_DIR = ROOT / ".tmp" / "snap"
BANDS = [("0.0-0.5", 0.5), ("0.5-0.7", 0.7), ("0.7-0.85", 0.85), ("0.85-1.0", 1.01)]
ISSUES = ["location_invalid", "location_outlier", "location_missing"]


def band(c: float) -> str:
    return next(name for name, hi in BANDS if c < hi)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--examples", type=int, default=5)
    ap.add_argument("--cache", action="store_true",
                    help="reuse/store the scanned assets as a pickle in .tmp/snap")
    args = ap.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cache = OUT_DIR / "assets.pkl"
    t0 = time.time()
    if args.cache and cache.exists():
        assets = pickle.loads(cache.read_bytes())
    else:
        assets = scan_library(LIBRARY, DB, str(OUT_DIR))
        if args.cache:
            cache.write_bytes(pickle.dumps(assets))
    t1 = time.time()
    findings = location.detect(assets, datetime.now())
    t2 = time.time()

    print(f"assets: {len(assets)} (scan {t1 - t0:.1f}s, detect {t2 - t1:.1f}s)")
    print(f"located: {sum(1 for a in assets if a.has_location)}")
    by_issue = Counter(f.issue for f in findings)
    print("\nfindings by issue:")
    for i in ISSUES:
        print(f"  {i}: {by_issue.get(i, 0)}")
    print("\nby issue and confidence band:")
    for i in ISSUES:
        c = Counter(band(f.confidence) for f in findings if f.issue == i)
        print(f"  {i}: " + ", ".join(f"{n}={c.get(n, 0)}" for n, _ in BANDS))
    for i in ISSUES:
        fs = [f for f in findings if f.issue == i]
        print(f"\n== {i}: {len(fs)} findings, first {args.examples} by confidence ==")
        fs.sort(key=lambda f: (-f.confidence, f.asset_id))
        for f in fs[:args.examples]:
            print(f"- {f.asset_id} conf={f.confidence} date={f.current['date']} "
                  f"cur={f.current['lat']},{f.current['lon']} proposed={f.proposed}")
            print(f"    {f.evidence}")


if __name__ == "__main__":
    main()
