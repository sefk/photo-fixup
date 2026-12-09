"""Run the date detectors on the real Photos snapshot and summarise the findings.

The library path is only used to build path strings; nothing under it is read.
Usage: uv run python scripts/dates_on_snapshot.py
"""
from __future__ import annotations

import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from photofix.detect.dates import detect  # noqa: E402
from photofix.scan_library import scan_library  # noqa: E402

LIBRARY = "/Volumes/ext1/Photos Library.photoslibrary"   # path strings only, never accessed
DB = "/Users/sefk/src/photo-fixup/data/snapshot/Photos.sqlite"
OUT = ".tmp/snap"


def reason(f) -> str:
    ev = f.evidence
    if f.issue == "date_implausible":
        if "existed" in ev:
            return "prerelease camera"
        if "firmware default" in ev:
            return "firmware default"
        if "after the current time" in ev:
            return "future"
        return "before 1990"
    if f.issue == "date_mismatch":
        if ev.startswith("file name"):
            return "filename"
        if ev.startswith("GPS time") or "GPS time" in ev:
            return "gps"
        return "exif"
    return "missing"


def main() -> None:
    assets = scan_library(LIBRARY, DB, OUT)
    by_id = {a.asset_id: a for a in assets}
    findings = detect(assets, datetime.now())
    print(f"{len(assets)} assets, {len(findings)} findings\n")
    print("by issue:")
    for k, n in sorted(Counter(f.issue for f in findings).items()):
        print(f"  {k:18} {n}")
    groups: dict[tuple[str, str], list] = defaultdict(list)
    for f in findings:
        groups[(f.issue, reason(f))].append(f)
    for (issue, why), fs in sorted(groups.items()):
        print(f"\n{issue} / {why}: {len(fs)}")
        if why == "prerelease camera":
            cams = Counter(by_id[f.asset_id].camera for f in fs)
            print("  cameras:", ", ".join(f"{c} x{n}" for c, n in cams.most_common(5)))
        for f in fs[:3]:
            a = by_id[f.asset_id]
            print(f"  - {a.filename} [{a.camera}] conf {f.confidence}")
            print(f"    current {f.current['date']} -> proposed {f.proposed}")
            print(f"    {f.evidence}")


if __name__ == "__main__":
    main()
