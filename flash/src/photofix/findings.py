"""Findings: what looks wrong, what to do about it, and the output files."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from .asset import Asset, iso_with_offset

CONFIDENCE_BANDS = ("0.00-0.50", "0.50-0.70", "0.70-0.90", "0.90-1.00")

FINDINGS_NAME = "findings.jsonl"
ASSETS_NAME = "assets.jsonl"
SUMMARY_NAME = "summary.json"


@dataclass
class Finding:
    id: str
    asset_id: str
    path: str
    category: str
    issue: str
    current: dict[str, Any] = field(default_factory=dict)
    proposed: dict[str, Any] | None = None
    confidence: float = 0.0
    evidence: str = ""
    group: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def finding_id(asset_id: str, issue: str) -> str:
    """Stable per (asset, issue), so reruns on the same input agree."""

    digest = hashlib.sha1(f"{asset_id}|{issue}".encode("utf-8")).hexdigest()
    return f"f-{digest[:10]}"


def make_finding(
    asset: Asset,
    category: str,
    issue: str,
    proposed: dict[str, Any] | None,
    confidence: float,
    evidence: str,
    group: str | None = None,
) -> Finding:
    return Finding(
        id=finding_id(asset.asset_id, issue),
        asset_id=asset.asset_id,
        path=asset.path,
        category=category,
        issue=issue,
        current={
            "date": iso_with_offset(asset.date, asset.tz_offset),
            "lat": asset.lat,
            "lon": asset.lon,
        },
        proposed=proposed,
        confidence=round(float(confidence), 2),
        evidence=evidence,
        group=group,
    )


def confidence_band(confidence: float) -> str:
    value = max(0.0, min(1.0, float(confidence)))
    if value < 0.50:
        return CONFIDENCE_BANDS[0]
    if value < 0.70:
        return CONFIDENCE_BANDS[1]
    if value < 0.90:
        return CONFIDENCE_BANDS[2]
    return CONFIDENCE_BANDS[3]


def _year_of(finding_dict: dict[str, Any]) -> str:
    current = finding_dict.get("current") or {}
    date = current.get("date")
    if isinstance(date, str) and len(date) >= 4 and date[:4].isdigit():
        return date[:4]
    return "unknown"


def _count_by(findings: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for finding in findings:
        value = finding.get(key)
        name = str(value) if value is not None else "unknown"
        counts[name] = counts.get(name, 0) + 1
    return dict(sorted(counts.items()))


def summarize(
    assets: list[Asset],
    findings: list[Finding],
    duration_s: float,
    mode: str,
    source: str,
) -> dict[str, Any]:
    dicts = [f.to_dict() for f in findings]
    by_confidence = {band: 0 for band in CONFIDENCE_BANDS}
    by_year: dict[str, int] = {}
    for finding in dicts:
        by_confidence[confidence_band(finding.get("confidence") or 0.0)] += 1
        year = _year_of(finding)
        by_year[year] = by_year.get(year, 0) + 1
    return {
        "mode": mode,
        "source": source,
        "assets_scanned": len(assets),
        "findings_total": len(dicts),
        "by_issue": _count_by(dicts, "issue"),
        "by_category": _count_by(dicts, "category"),
        "by_year": dict(sorted(by_year.items())),
        "by_confidence": by_confidence,
        "scan_seconds": round(float(duration_s), 1),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }


def _write_jsonl(path: str, rows: list[dict[str, Any]]) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def write_outputs(
    out_dir: str,
    assets: list[Asset],
    findings: list[Finding],
    duration_s: float,
    mode: str,
    source: str,
) -> None:
    """Write findings.jsonl, assets.jsonl and summary.json into ``out_dir``."""

    os.makedirs(out_dir, exist_ok=True)
    rows = sorted((f.to_dict() for f in findings), key=lambda d: d["id"])
    _write_jsonl(os.path.join(out_dir, FINDINGS_NAME), rows)
    _write_jsonl(
        os.path.join(out_dir, ASSETS_NAME), [a.to_dict() for a in assets]
    )
    summary = summarize(assets, findings, duration_s, mode, source)
    with open(os.path.join(out_dir, SUMMARY_NAME), "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, sort_keys=True)
        handle.write("\n")


def _read_jsonl(path: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not os.path.exists(path):
        return rows
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def read_findings(out_dir: str) -> list[dict[str, Any]]:
    return _read_jsonl(os.path.join(out_dir, FINDINGS_NAME))


def read_assets(out_dir: str) -> list[Asset]:
    return [Asset.from_dict(row) for row in _read_jsonl(os.path.join(out_dir, ASSETS_NAME))]
