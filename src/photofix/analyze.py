"""Analyze: scan + detectors + output files."""
from __future__ import annotations

import time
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

DETECTORS = [detect_dates.detect, detect_location.detect]


def run_analyze(out_dir, folder=None, library=None, db=None) -> dict:
    """Run analyze over a folder (folder mode) and write the outputs."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()

    if library is not None:
        raise NotImplementedError("library mode: task T6")
    if folder is None:
        raise ValueError("need --folder or --library")

    folder = Path(folder).resolve()
    assets = scan_folder(folder, out_dir)

    findings: list[Finding] = []
    for detect in DETECTORS:
        findings.extend(detect(assets))
    findings = finalize(findings)

    write_findings(out_dir / "findings.jsonl", findings)
    write_assets(out_dir / "assets.jsonl", assets)

    duration = time.monotonic() - started
    summary = summarize(findings, assets, duration, mode="folder", source=str(folder))
    write_summary(out_dir / "summary.json", summary)
    print(f"analyze: {len(assets)} assets, {len(findings)} findings -> {out_dir}")
    return summary