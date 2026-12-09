"""Run the date_shifted detector on the Photos snapshot and summarise.

Usage: uv run python scripts/shifted_on_snapshot.py

The library path is only used to build path strings; nothing under it is
opened. The database is the read-only snapshot.
"""
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from photofix.detect import shifted  # noqa: E402
from photofix.scan_library import scan_library  # noqa: E402

LIBRARY = "/Volumes/ext1/Photos Library.photoslibrary"
DB = "/Users/sefk/src/photo-fixup/data/snapshot/Photos.sqlite"
OUT = ".tmp/snap"


def method_of(f) -> str:
    if "-seq-" in (f.group or ""):
        return "C"
    if "own GPS time" in f.evidence:
        return "B"
    return "A"


def main() -> None:
    t0 = time.monotonic()
    assets = scan_library(LIBRARY, DB, OUT)
    cam = {a.asset_id: a.camera for a in assets}
    print(f"scanned {len(assets)} assets in {time.monotonic() - t0:.1f} s")
    t0 = time.monotonic()
    found = shifted.detect(assets, datetime.now())
    print(f"date_shifted: {len(found)} findings in {time.monotonic() - t0:.1f} s")

    by = Counter((method_of(f), cam.get(f.asset_id, "?")) for f in found)
    print("\nfindings by method and camera:")
    for (m, c), n in sorted(by.items(), key=lambda kv: (kv[0][0], -kv[1])):
        print(f"  {m}  {n:6d}  {c}")
    print("\ntotals by method:",
          dict(Counter(method_of(f) for f in found)))

    groups: dict[str, list] = {}
    for f in found:
        groups.setdefault(f.group or f.id, []).append(f)
    print(f"\n{len(groups)} groups (method, conf, photos, camera/group, evidence):")
    for g, fs in sorted(groups.items(), key=lambda kv: (method_of(kv[1][0]), kv[0])):
        f = fs[0]
        print(f"  {method_of(f)} {f.confidence:.2f} {len(fs):4d}  {g}\n"
              f"      {f.evidence}")


if __name__ == "__main__":
    main()
