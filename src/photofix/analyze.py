"""Analyze: scan + detectors + output files."""
from __future__ import annotations

import sys
import time
from collections import Counter
from pathlib import Path

from photofix import detect_dates, detect_location
from photofix.findings import (
    finalize,
    summarize,
    write_assets,
    write_findings,
    write_summary,
)
from photofix.model import Finding
from photofix.scan_folder import scan_folder
from photofix.scan_library import make_snapshot, scan_library

DETECTORS = [detect_dates.detect, detect_location.detect]


def run_analyze(out_dir, folder=None, library=None, db=None,
                exif: bool = True) -> dict:
    """Run analyze over a folder or Photos library snapshot, write outputs."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()

    if library is not None:
        library = Path(library).resolve()
        if db is None:
            db = make_snapshot(library, out_dir)
        assets = scan_library(library, db, out_dir, exif=exif)
        mode, source = "library", str(library)
    elif folder is None:
        raise ValueError("need --folder or --library")
    else:
        folder = Path(folder).resolve()
        assets = scan_folder(folder, out_dir)
        mode, source = "folder", str(folder)

    findings: list[Finding] = []
    for detect in DETECTORS:
        findings.extend(detect(assets))
    findings = finalize(findings)

    write_findings(out_dir / "findings.jsonl", findings)
    write_assets(out_dir / "assets.jsonl", assets)

    duration = time.monotonic() - started
    summary = summarize(findings, assets, duration, mode=mode, source=source)
    if library is not None:
        summary["db"] = str(db)
    write_summary(out_dir / "summary.json", summary)

    by_issue = Counter(f.issue for f in findings)
    issues = ", ".join(f"{issue}={n}" for issue, n in sorted(by_issue.items()))
    print(
        f"analyze: {len(assets)} assets, {len(findings)} findings "
        f"[{issues or 'none'}] in {duration:.2f}s -> {out_dir}",
        file=sys.stderr,
    )
    return summary