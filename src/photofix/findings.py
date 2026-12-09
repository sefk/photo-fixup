"""Finding ids, dedupe/finalize, and jsonl / summary I/O."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from photofix.model import Asset, Finding


def finding_id(asset_id: str, issue: str) -> str:
    """Stable id: 'f-' + sha1(f'{asset_id}|{issue}')[:10]."""
    digest = hashlib.sha1(f"{asset_id}|{issue}".encode()).hexdigest()
    return "f-" + digest[:10]


def finalize(findings: list[Finding]) -> list[Finding]:
    """Dedupe by (asset_id, issue) keeping highest confidence, round and clamp
    confidence to [0, 1], assign ids, sort by (asset_id, issue)."""
    best: dict[tuple[str, str], Finding] = {}
    for f in findings:
        key = (f.asset_id, f.issue)
        existing = best.get(key)
        if existing is None or f.confidence > existing.confidence:
            best[key] = f
    out = []
    for f in best.values():
        f.confidence = round(max(0.0, min(1.0, f.confidence)), 2)
        f.id = finding_id(f.asset_id, f.issue)
        out.append(f)
    out.sort(key=lambda f: (f.asset_id, f.issue))
    return out


def _write_jsonl(path: str | Path, records: list[dict]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for record in records:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def _read_jsonl(path: str | Path) -> list[dict]:
    records = []
    with Path(path).open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def write_findings(path: str | Path, findings: list[Finding]) -> None:
    _write_jsonl(path, [f.to_dict() for f in findings])


def read_findings(path: str | Path) -> list[Finding]:
    return [Finding.from_dict(d) for d in _read_jsonl(path)]


def write_assets(path: str | Path, assets: list[Asset]) -> None:
    _write_jsonl(path, [a.to_dict() for a in assets])


def read_assets(path: str | Path) -> list[Asset]:
    return [Asset.from_dict(d) for d in _read_jsonl(path)]


_BANDS = (
    ("0.0-0.5", lambda c: c < 0.5),
    ("0.5-0.7", lambda c: 0.5 <= c < 0.7),
    ("0.7-0.9", lambda c: 0.7 <= c < 0.9),
    ("0.9-1.0", lambda c: c >= 0.9),
)


def summarize(
    findings: list[Finding],
    assets: list[Asset],
    duration_seconds: float,
    mode: str,
    source: str,
) -> dict:
    """Counts for summary.json."""
    by_issue = Counter(f.issue for f in findings)
    by_category = Counter(f.category for f in findings)

    year_of_asset = {}
    for a in assets:
        if a.date is not None:
            year_of_asset[a.asset_id] = str(a.date.year)
    years = Counter(year_of_asset.get(f.asset_id, "unknown") for f in findings)

    by_confidence = Counter()
    for f in findings:
        for name, in_band in _BANDS:
            if in_band(f.confidence):
                by_confidence[name] += 1
                break
    by_confidence = {name: by_confidence.get(name, 0) for name, _ in _BANDS}

    return {
        "assets_scanned": len(assets),
        "findings_total": len(findings),
        "by_issue": dict(by_issue),
        "by_category": dict(by_category),
        "by_year": dict(years),
        "by_confidence": by_confidence,
        "duration_seconds": duration_seconds,
        "mode": mode,
        "source": source,
    }


def write_summary(path: str | Path, summary: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
