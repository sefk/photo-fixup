"""End-to-end: build the demo fixture, run analyze on it, score the findings.

This is how we measure the detectors: precision/recall against the planted
error manifest, and whether the proposed values are right. If a planted case
is missed, the fixture is right and the detector is wrong -- do not tune the
fixture to the detectors.
"""
from __future__ import annotations

import json
from datetime import datetime

import pytest

from photofix import analyze
from photofix.model import Finding
from demo_fixture import build

DATE_TOLERANCE_S = 60
COORD_TOLERANCE_DEG = 0.01


@pytest.fixture(scope="module")
def scored(tmp_path_factory):
    """Build the fixture once, analyze it, return (manifest, findings)."""
    root = tmp_path_factory.mktemp("photos")
    manifest = build(root)
    out = tmp_path_factory.mktemp("out")
    analyze.run_analyze(out, folder=root)
    findings = [Finding.from_dict(json.loads(line))
                for line in (out / "findings.jsonl").read_text().splitlines()
                if line.strip()]
    return manifest, findings


def _parse_proposed_date(value: str) -> datetime:
    return datetime.fromisoformat(value[:19])


def test_precision_recall_proposals_and_negatives(scored):
    manifest, findings = scored

    expected = {(m["asset_id"], m["issue"]) for m in manifest}
    # location_missing on an asset with a planted date_shifted is not scored:
    # after the shift is applied those photos would get locations too
    date_shifted_assets = {m["asset_id"] for m in manifest
                           if m["issue"] == "date_shifted"}

    found = {(f.asset_id, f.issue) for f in findings
             if not (f.issue == "location_missing"
                     and f.asset_id in date_shifted_assets)}

    tp = found & expected
    missed = expected - found
    extra = found - expected
    precision = len(tp) / len(found) if found else 1.0
    recall = len(tp) / len(expected) if expected else 1.0

    print(f"\nplanted: {len(expected)}  findings: {len(found)}  "
          f"true positives: {len(tp)}")
    print(f"precision: {precision:.3f}  recall: {recall:.3f}")
    print(f"missed ({len(missed)}):")
    for asset_id, issue in sorted(missed):
        print(f"  {asset_id}  {issue}")
    print(f"extra ({len(extra)}):")
    for asset_id, issue in sorted(extra):
        print(f"  {asset_id}  {issue}")

    assert recall >= 0.9, f"recall {recall:.3f} < 0.9"
    assert precision >= 0.9, f"precision {precision:.3f} < 0.9"

    # --- proposed values -------------------------------------------------
    by_key = {(f.asset_id, f.issue): f for f in findings}
    mismatches = []
    for m in manifest:
        proposal = m["proposed"]
        if proposal is None:
            continue
        key = (m["asset_id"], m["issue"])
        if key not in expected & found:
            continue  # already counted as missed
        finding = by_key[key]
        if "date" in proposal:
            got = finding.proposed.get("date") if finding.proposed else None
            if got is None:
                mismatches.append(f"{m['asset_id']} {m['issue']}: "
                                 f"expected date proposal, got none")
                continue
            diff = abs((_parse_proposed_date(got)
                        - _parse_proposed_date(proposal["date"])).total_seconds())
            if diff > DATE_TOLERANCE_S:
                mismatches.append(f"{m['asset_id']} {m['issue']}: proposed date "
                                  f"{got[:19]} != expected {proposal['date']} "
                                  f"({diff:.0f}s off)")
        elif "lat" in proposal:
            got = finding.proposed or {}
            lat, lon = got.get("lat"), got.get("lon")
            if lat is None or lon is None:
                mismatches.append(f"{m['asset_id']} {m['issue']}: "
                                 f"expected location proposal, got none")
                continue
            if (abs(lat - proposal["lat"]) > COORD_TOLERANCE_DEG
                    or abs(lon - proposal["lon"]) > COORD_TOLERANCE_DEG):
                mismatches.append(f"{m['asset_id']} {m['issue']}: proposed "
                                  f"({lat}, {lon}) != expected "
                                  f"({proposal['lat']}, {proposal['lon']})")
    print(f"proposal mismatches ({len(mismatches)}):")
    for line in mismatches:
        print(f"  {line}")
    assert not mismatches

    # --- negatives ------------------------------------------------------------
    bad_negatives = sorted({f.asset_id for f in findings
                            if f.asset_id.startswith("negatives/")})
    print(f"findings on negatives/: {bad_negatives}")
    assert not bad_negatives, f"findings on negatives: {bad_negatives}"
