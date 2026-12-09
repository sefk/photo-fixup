"""The `analyze` pipeline: scan -> detect -> dedupe -> findings.jsonl/summary.json.

Outputs under OUT (decisions.json, if present, is never touched):
  assets.jsonl    one line per asset, for review's neighbour strip
  findings.jsonl  sorted by (category, issue, current date, asset_id)
  summary.json    counts, timings, errors
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from collections import Counter
from datetime import datetime
from pathlib import Path

from .detect import dates, location, shifted
from .model import Asset, Finding
from .scan_folder import scan_folder
from .scan_library import scan_library

# (name, detect(assets, now) -> list[Finding]); tests may replace this list.
DETECTORS = [
    ("dates", dates.detect),
    ("shifted", shifted.detect),
    ("location", location.detect),
]

BANDS = [("0.0-0.5", 0.5), ("0.5-0.7", 0.7), ("0.7-0.85", 0.85), ("0.85-1.0", 1.01)]
LOCATION_PRIORITY = ["location_invalid", "location_outlier", "location_missing"]


# ---------------------------------------------------------------- progress

class Progress:
    """Prints "scanning 12000/97000 (12%) 34 s" to stderr with \\r updates."""

    def __init__(self, stream=None, label: str = "scanning", interval: float = 0.2):
        self.stream = stream if stream is not None else sys.stderr
        self.label = label
        self.interval = interval
        self.t0 = time.monotonic()
        self.last = 0.0
        self.shown = False

    def __call__(self, done: int, total: int | None = None) -> None:
        now = time.monotonic()
        final = total is not None and done >= total
        if not final and now - self.last < self.interval:
            return
        self.last = now
        secs = int(now - self.t0)
        if total:
            text = f"{self.label} {done}/{total} ({100 * done // total}%) {secs} s"
        else:
            text = f"{self.label} {done} {secs} s"
        self.stream.write("\r" + text + "   ")
        self.stream.flush()
        self.shown = True

    def finish(self) -> None:
        if self.shown:
            self.stream.write("\n")
            self.stream.flush()


# ------------------------------------------------------------------- files

def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _jsonl(rows: list[dict]) -> str:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def asset_row(a: Asset) -> dict:
    return {"asset_id": a.asset_id, "path": a.path, "filename": a.filename,
            "date": a.iso_date(), "lat": a.lat, "lon": a.lon, "camera": a.camera,
            "kind": a.kind, "date_from_metadata": a.date_from_metadata}


# ------------------------------------------------------------------ dedupe

def _date_rank(f: Finding) -> tuple:
    # higher is better: implausible first, then confidence, then shifted
    return (f.issue == "date_implausible", f.confidence,
            f.issue == "date_shifted", f.issue)


def _location_rank(f: Finding) -> tuple:
    return (f.confidence, -LOCATION_PRIORITY.index(f.issue)
            if f.issue in LOCATION_PRIORITY else -len(LOCATION_PRIORITY))


def dedupe(findings: list[Finding]) -> list[Finding]:
    """At most one date finding and one location finding per asset."""
    best: dict[tuple[str, str], Finding] = {}
    for f in findings:
        key = (f.asset_id, f.category)
        rank = _date_rank if f.category == "date" else _location_rank
        cur = best.get(key)
        if cur is None or rank(f) > rank(cur):
            best[key] = f
    return list(best.values())


def sort_key(f: Finding) -> tuple:
    return (f.category, f.issue, (f.current or {}).get("date") or "", f.asset_id)


# ----------------------------------------------------------------- summary

def band(conf: float) -> str:
    for name, hi in BANDS:
        if conf < hi:
            return name
    return BANDS[-1][0]


def _year(f: Finding) -> str:
    d = (f.current or {}).get("date")
    return d[:4] if d and d[:4].isdigit() else "unknown"


def _count(items) -> dict:
    return dict(sorted(Counter(items).items()))


# ------------------------------------------------------------------- main

def run_analyze(mode: str, root: str, db: str | None, out_dir, now: datetime | None = None) -> dict:
    """Run the pipeline; returns the summary dict (also written to OUT)."""
    if mode not in ("folder", "library"):
        raise ValueError(f"mode must be 'folder' or 'library', not {mode!r}")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    now = now or datetime.now()
    started = datetime.now().astimezone()
    t0 = time.monotonic()
    root = os.path.abspath(root)
    db = os.path.abspath(db) if db else None

    # 1. scan
    prog = Progress()
    try:
        if mode == "folder":
            assets = scan_folder(root, str(out), prog)
        else:
            assets = scan_library(root, db, str(out), prog)
    finally:
        prog.finish()
    scan_s = time.monotonic() - t0
    print(f"scanned {len(assets)} assets in {scan_s:.1f} s", file=sys.stderr)

    # 2. assets.jsonl
    _atomic_write(out / "assets.jsonl", _jsonl([asset_row(a) for a in assets]))

    # 3. detectors; a failing one must not kill the run
    raw: list[Finding] = []
    timings: dict[str, float] = {"scan": round(scan_s, 3)}
    counts: dict[str, int] = {}
    errors: list[str] = []
    for name, detect in DETECTORS:
        t1 = time.monotonic()
        try:
            found = list(detect(assets, now))
        except Exception as e:
            traceback.print_exc(file=sys.stderr)
            errors.append(f"{name}: {type(e).__name__}: {e}")
            found = []
        timings[name] = round(time.monotonic() - t1, 3)
        counts[name] = len(found)
        raw.extend(found)
        print(f"detector {name}: {len(found)} findings in {timings[name]:.2f} s",
              file=sys.stderr)

    findings = sorted(dedupe(raw), key=sort_key)
    if len(findings) != len(raw):
        print(f"deduplicated {len(raw)} -> {len(findings)} findings", file=sys.stderr)

    # 4. findings.jsonl (decisions.json is deliberately left alone)
    _atomic_write(out / "findings.jsonl", _jsonl([f.to_dict() for f in findings]))

    # 5. summary.json
    summary = {
        "mode": mode,
        "root": root,
        "db": db,
        "started_at": started.isoformat(timespec="seconds"),
        "duration_s": round(time.monotonic() - t0, 3),
        "assets_scanned": len(assets),
        "photos": sum(1 for a in assets if a.kind != "video"),
        "videos": sum(1 for a in assets if a.kind == "video"),
        "findings_total": len(findings),
        "by_issue": _count(f.issue for f in findings),
        "by_category": _count(f.category for f in findings),
        "by_year": _count(_year(f) for f in findings),
        "by_confidence_band": {name: sum(1 for f in findings if band(f.confidence) == name)
                               for name, _ in BANDS},
        "errors": errors,
        "timings_s": timings,
        "detector_findings": counts,
    }
    _atomic_write(out / "summary.json", json.dumps(summary, indent=1) + "\n")
    print(f"{len(findings)} findings: " + ", ".join(
        f"{k} {v}" for k, v in summary["by_issue"].items()), file=sys.stderr)
    return summary
